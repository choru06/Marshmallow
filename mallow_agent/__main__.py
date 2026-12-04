import argparse
import signal
import sys

from .core import Runtime
from .openai_provider import OpenAIProvider
from .protocol import serve
from .providers import MockProvider


def main():
    # The UI first sends SIGTERM. Unwind HTTP and subprocess.run's child
    # cleanup rather than orphaning an ongoing Secret Service lookup.
    def terminate(_signum, _frame):
        raise SystemExit(143)
    signal.signal(signal.SIGTERM, terminate)
    parser = argparse.ArgumentParser(description="Mallow AI preview; offline unless explicitly enabled")
    parser.add_argument("--openai-model", help="Enable the OpenAI Responses API provider (Secret Service key)")
    args = parser.parse_args()
    providers = {"mock": MockProvider()}
    if args.openai_model is not None:
        try:
            providers["openai"] = OpenAIProvider(args.openai_model)
        except ValueError:
            parser.error("invalid OpenAI model identifier")
    serve(sys.stdin.buffer, sys.stdout.buffer, Runtime(providers=providers))


if __name__ == "__main__":
    main()
