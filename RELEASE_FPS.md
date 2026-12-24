# FPS release scope

This release ships as a Minecraft launcher and FPS optimizer. Shift GUI source remains in the repository for later development, but its UI is hidden and its runtime is not installed, attached, or started. The launcher ignores saved `optimization.native_gui` values and `ASTREN_NATIVE_GUI` environment overrides.

Do not expose, enable, install, attach, or activate Shift GUI for any user unless Majed explicitly asks an agent to do so. This restriction applies to launcher UI, runtime defaults, command-line/environment switches, build packaging, and documentation that tells users how to activate it. General FPS work does not grant permission to reopen Shift GUI. Resume it in a future release only after Majed requests it.

Performance options remain configurable. Their FPS effect depends on the computer, Minecraft version, loader, mods, and graphics settings; do not claim a fixed FPS increase without measured benchmarks.
