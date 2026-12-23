"""Optional interactive desktop smoke test for Astren Client (requires pywebview)."""

from __future__ import annotations

from app import LauncherBridge


def main() -> None:
    bridge = LauncherBridge()
    boot = bridge.get_bootstrap_state()
    print(f"Loaded {boot['app_name']} v{boot['app_version']}")
    print(f"FPS Boost Suite mods: {len(boot['fps_boost_suite'])}")
    print(f"System RAM: {boot['system_ram_mb']} MB")


if __name__ == "__main__":
    main()
