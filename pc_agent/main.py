"""Entry point of the packaged exe (desk_agent.exe).

  desk_agent.exe              -> agent (radial menu, dial, tray)
  desk_agent.exe --settings   -> settings window (the tray starts it this way)
Imports are per mode, so the agent process never loads WebView2 / pythonnet.
"""
import sys


def main():
    if "--settings" in sys.argv[1:]:
        import config_editor
        config_editor.main()
    else:
        import agent
        agent.main()


if __name__ == "__main__":
    main()
