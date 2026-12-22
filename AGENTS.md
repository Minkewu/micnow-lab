# MicNow Mac setup

For the official test branch URL plus a configuration request, use the reviewed start.py and fetch_micnow.py from the same revision. Follow INSTALL.md. Use the existing clone or clone this exact branch once. From the original project run `python3 -B "$DIR/start.py" --agent HOST --apply` after review. This entry performs pinned verification, plan lookup and readback. No separate simulation, MCP or port discovery step is required. Preserve any --protect-app or explicit session restriction. The selected idle app may start or reopen. On choose_input ask once from choices, then resume with --input ID. Stop at ready_for_trial unless voice testing was separately requested. Never print credentials or change system input or device keys. Do not persistently install or publish without an explicit request.

Use install.py only for explicit installation. Preserve existing projects and review USAGE.md for distribution terms.
