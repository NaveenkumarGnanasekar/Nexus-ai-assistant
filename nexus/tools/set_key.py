"""Store an API key without ever echoing it:  python -m nexus.tools.set_key groq"""
import getpass
import sys

from ..services import secrets_store


def main() -> int:
    name = (sys.argv[1] if len(sys.argv) > 1 else "groq").lower()
    key = getpass.getpass(f"Paste your {name} API key (input hidden): ").strip()
    if not key:
        print("Nothing entered."); return 1
    print(f"Saved to: {secrets_store.set_key(name, key)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
