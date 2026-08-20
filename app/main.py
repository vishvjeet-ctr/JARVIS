import os
import sys
import time
import argparse
import logging
from pathlib import Path
from app.config import config, LOGS_DIR
from app.agent.agent import JarvisAgent
from app.health import print_system_check

# Force UTF-8 on Windows
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# Configure logging
log_file = LOGS_DIR / f"jarvis_{time.strftime('%Y%m%d')}.log"
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] [%(name)s] %(message)s",
    handlers=[
        logging.FileHandler(log_file, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger("JARVIS.Main")


def main():
    parser = argparse.ArgumentParser(description="JARVIS - Voice-Controlled Windows AI Assistant")
    parser.add_argument("--no-gui", action="store_true", help="Run in headless console/voice mode without desktop GUI")
    parser.add_argument("--no-voice", action="store_true", help="Disable microphone listening (keyboard/text only)")
    parser.add_argument("--command", type=str, help="Execute a single command and exit")
    parser.add_argument("--check", action="store_true", help="Run live health checks (pings OpenRouter & ElevenLabs)")

    args = parser.parse_args()

    print("=" * 60)
    print("        J.A.R.V.I.S. — WINDOWS AI ASSISTANT        ")
    print("=" * 60)
    logger.info(f"System configuration: {config.safe_summary()}")

    agent = JarvisAgent()

    # Startup health check (non-fatal; warnings never block startup)
    try:
        print_system_check(live=args.check)
    except Exception as e:
        logger.warning(f"Health check failed to run: {e}")

    # Single-shot command mode
    if args.command:
        print(f"\n[JARVIS COMMAND]: {args.command}")
        res = agent.process_command(args.command)
        print(f"[JARVIS RESPONSE]: {res.get('spoken_summary') or res.get('response') or 'Done.'}")
        return

    # Start voice listening
    use_voice = not args.no_voice
    agent.start(run_voice=use_voice)

    if not args.no_gui:
        # Launch Modern CustomTkinter Desktop GUI
        try:
            from app.ui.gui import JarvisGUI
            gui = JarvisGUI(agent)
            gui.run()
        except Exception as e:
            logger.warning(f"GUI launch failed ({e}), falling back to console loop.")
            _run_console_loop(agent)
    else:
        _run_console_loop(agent)


def _run_console_loop(agent: JarvisAgent):
    """Fallback interactive console loop for headless / CLI mode."""
    print("\nJARVIS is running. Speak via microphone or type commands below (type 'exit' to quit):")
    try:
        while True:
            try:
                cmd = input("\nUser > ").strip()
                if not cmd:
                    continue
                if cmd.lower() in ["exit", "quit", "q"]:
                    break
                agent.process_command(cmd)
            except EOFError:
                break
    except KeyboardInterrupt:
        pass
    finally:
        agent.stop()
        print("\nJARVIS offline.")


if __name__ == "__main__":
    main()
