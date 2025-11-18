import argparse

from atomic_processor import AtomicTagProcessor
from cluster_pipeline import ClusterPipeline
from config import load_settings
from processor import NoteProcessor


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="xhs-ADHD processing toolkit")
    parser.add_argument(
        "--mode",
        choices=("process_notes", "cluster_phrases", "atomic_tags"),
        default="process_notes",
        help="选择运行模式：处理笔记/聚类短语/生成原子标签。",
    )
    return parser.parse_args()


def main() -> None:
    settings = load_settings()
    args = parse_args()

    if args.mode == "process_notes":
        NoteProcessor(settings).run()
    elif args.mode == "cluster_phrases":
        ClusterPipeline(settings).run()
    elif args.mode == "atomic_tags":
        AtomicTagProcessor(settings).run()
    else:
        raise ValueError(f"未知模式: {args.mode}")


if __name__ == "__main__":
    main()
