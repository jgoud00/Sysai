import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from training.common import train, training_parser


def main():
    train("dpo", training_parser("dpo").parse_args())


if __name__ == "__main__":
    main()
