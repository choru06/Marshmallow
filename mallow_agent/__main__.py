import argparse
import sys

from .core import Runtime
from .openai_provider import OpenAIProvider
from .protocol import serve
from .providers import MockProvider


def main():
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
