"""ATLAS Phase 10 — cutover toolkit. Live system untouched until this runs,
AND ONLY in "shadow" mode (the 1-week dual-run gate) first.

Modes:
  enable_shadow(): provider stays `mnemosyne`. Symlink atlas into plugins and
                   add `atlas_shadow: true` marker. Mnemosyne remains primary;
                   ATLAS logs recall in shadow for comparison. READ-ONLY vs live.
  cutover():       FULL switch — backup Mnemosyne, fresh migration, parity
                   report, config flipped to atlas. Only valid AFTER a passing
                   shadow week (recall_eval gates it).
  rollback():      provider → mnemosyne, remove atlas symlink. Archive kept.
"""

from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

from . import config

MNEMO_DIR = Path.home() / ".hermes" / "mnemosyne"
CONFIG_YAML = Path.home() / ".hermes" / "config.yaml"
PLUGINS_DIR = Path.home() / ".hermes" / "plugins"


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def enable_shadow() -> Dict[str, Any]:
    """Phase 10 shadow mode: atlas plugin discoverable, config untouched except
    an `atlas: shadow` flag. Mnemosyne is STILL the provider = primary."""
    steps: Dict[str, Any] = {}
    link = PLUGINS_DIR / "atlas"
    target = config.ATLAS_ROOT
    PLUGINS_DIR.mkdir(parents=True, exist_ok=True)
    try:
        expected_link = Path(target) / "atlas"
        if link.is_symlink() and link.resolve() in (Path(target), expected_link):
            steps["link"] = {"ok": True, "note": "already linked"}
        elif link.exists():
            steps["link"] = {"ok": False, "error": f"{link} exists and isn't ours"}
        else:
            link.symlink_to(expected_link)
            steps["link"] = {"ok": True, "link": str(link)}
    except OSError as e:
        steps["link"] = {"ok": False, "error": str(e)}

    # Memory-provider discovery: the link above points at
    # atlas-memory/atlas/ (a thin bridge that imports atlas_memory). Verify
    # the bridge exists so `provider: atlas` would resolve later.
    bridge = Path(target) / "atlas"
    if bridge.is_dir() and (bridge / "__init__.py").exists():
        steps["bridge"] = {"ok": True, "note": "atlas/ bridge present"}
    else:
        steps["bridge"] = {"ok": False, "error": f"{bridge} missing — discovery won't find 'atlas'"}

    text = CONFIG_YAML.read_text()
    if "atlas_shadow" not in text:
        backup = CONFIG_YAML.with_suffix(f".yaml.pre-shadow-{_today()}")
        shutil.copy2(CONFIG_YAML, backup)
        text = text.replace("memory:\n", "memory:\n  atlas_shadow: true  # Phase 10 shadow week (added by ATLAS)\n", 1)
        CONFIG_YAML.write_text(text)
        steps["config"] = {"ok": True, "backup": str(backup), "change": "added atlas_shadow flag only"}
    else:
        steps["config"] = {"ok": True, "note": "flag already present"}
    steps["provider"] = {"ok": True, "value": "mnemosyne (unchanged — shadow mode)"}
    ok = all(s.get("ok") for s in steps.values())
    return {"ok": ok, "mode": "shadow", "steps": steps,
            "next": "use Hermes normally for ~1 week, then run: python -m atlas_memory.cli shadow-eval"}


def cutover(store) -> Dict[str, Any]:
    from .migration import import_memory_docs, import_mnemosyne, parity_report
    from .shadow import recall_eval

    gate = recall_eval(store)
    if gate.get("turns", 0) < 10:
        return {
            "ok": False,
            "aborted": "shadow gate not met",
            "reason": f"only {gate.get('turns', 0)} shadow turns logged (need ≥10, ideally 1 week)",
            "hint": "run enable_shadow, use Hermes normally, then shadow-eval",
        }

    report: Dict[str, Any] = {"gate": gate, "steps": {}}
    # 1. backup
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    archive = Path.home() / ".hermes" / f"mnemosyne-archive-{stamp}"
    if MNEMO_DIR.exists():
        shutil.copytree(MNEMO_DIR, archive)
        report["steps"]["backup"] = {"ok": True, "archive": str(archive)}
    else:
        return {"ok": False, "aborted": f"no mnemosyne dir at {MNEMO_DIR}", **report}
    # 2. fresh migration into live store
    report["steps"]["migrate"] = import_mnemosyne(store)
    report["steps"]["docs"] = import_memory_docs(store)
    report["steps"]["parity"] = parity_report(store)
    # 3. config flip (backup config, comment old provider, set atlas)
    backup = CONFIG_YAML.with_suffix(f".yaml.pre-atlas-{stamp}")
    shutil.copy2(CONFIG_YAML, backup)
    text = CONFIG_YAML.read_text()
    text = text.replace("  provider: mnemosyne\n",
                        f"  # provider: mnemosyne  # pre-ATLAS {_today()} (rollback: uncomment, comment atlas)\n  provider: atlas\n", 1)
    CONFIG_YAML.write_text(text)
    report["steps"]["config"] = {"ok": True, "backup": str(backup)}
    # 4. plugin link (idempotent)
    link = PLUGINS_DIR / "atlas"
    if link.is_symlink():
        report["steps"]["link"] = {"ok": True, "note": "already linked (from shadow)"}
    else:
        link.symlink_to(config.ATLAS_ROOT)
        report["steps"]["link"] = {"ok": True, "link": str(link)}
    report["finished_at"] = datetime.now(timezone.utc).isoformat()
    report["ok"] = all(s.get("ok") for s in report["steps"].values() if isinstance(s, dict))
    return report


def rollback() -> Dict[str, Any]:
    text = CONFIG_YAML.read_text()
    out = []
    for line in text.splitlines():
        if "provider: atlas" in line:
            out.append(line.replace("provider: atlas", "provider: mnemosyne"))
        elif "# provider: mnemosyne  # pre-ATLAS" in line:
            continue  # drop the commented-out old value
        else:
            out.append(line)
    CONFIG_YAML.write_text("\n".join(out) + "\n")
    link = PLUGINS_DIR / "atlas"
    if link.is_symlink():
        link.unlink()
    return {"ok": True,
            "note": "provider back to mnemosyne; atlas symlink removed; mnemosyne archive untouched; restart the Hermes gateway"}
