"""T0: the radial menu with the hotkey and the mouse wheel only -- no dial (agent.py adds it).

Same menu as agent.py (menu.py): the hotkey opens it pinned, the wheel over the circle selects.
Without the dial a slot cannot be run (12/01: the hotkey pins / closes, it does not run).

Run:  python t0_mouse.py       (Ctrl+C in the console to quit)
Log:  usage_log.csv  (time, event, slot label, foreground exe) -- for 'do I really use it'.
"""
import agent


def main():
    agent.main(dial=False)


if __name__ == "__main__":
    main()
