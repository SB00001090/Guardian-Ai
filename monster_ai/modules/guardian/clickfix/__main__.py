"""CLI for Guardian ClickFix detection, review, and optional local watching."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from monster_ai.modules.guardian.clickfix.service import ClickFixService


def _service(args: argparse.Namespace) -> ClickFixService:
    return ClickFixService(
        data_dir=args.data_dir,
        use_local_llm=not args.no_llm,
        ollama_url=args.ollama_url,
        model=args.model,
        clear_clipboard=args.clear_clipboard,
        correlate_run_mru=not args.no_run_mru,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Guardian AI ClickFix detection (local, defensive, no upload)."
    )
    parser.add_argument("--data-dir", default="data/guardian")
    parser.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    parser.add_argument("--model", default="llama3.2:3b")
    parser.add_argument("--no-llm", action="store_true", help="Use rules and the knowledge base only")
    parser.add_argument(
        "--clear-clipboard",
        action="store_true",
        help="Opt-in: clear the clipboard after a detection. Off by default.",
    )
    parser.add_argument("--no-run-mru", action="store_true", help="Skip RunMRU correlation")
    sub = parser.add_subparsers(dest="command", required=True)

    analyze = sub.add_parser("analyze", help="Analyze page text, a clipboard excerpt, or a command line")
    analyze.add_argument("--text", required=True)
    analyze.add_argument("--source", default="text", choices=["text", "clipboard", "page", "process"])

    process = sub.add_parser("analyze-process", help="Analyze one observed process command line")
    process.add_argument("--parent", required=True)
    process.add_argument("--name", required=True)
    process.add_argument("--command-line", required=True)

    watch = sub.add_parser("watch", help="Watch clipboard and/or processes on this machine")
    watch.add_argument("--clipboard", action="store_true")
    watch.add_argument("--processes", action="store_true")
    watch.add_argument("--interval", type=float, default=1.0)

    sub.add_parser("status", help="Show module and knowledge-base status")

    kb = sub.add_parser("kb", help="Review, list, or export the local knowledge base")
    kb_sub = kb.add_subparsers(dest="kb_command", required=True)
    kb_list = kb_sub.add_parser("list")
    kb_list.add_argument("--status", choices=["pending", "approved", "rejected"])
    approve = kb_sub.add_parser("approve")
    approve.add_argument("pattern_id")
    reject = kb_sub.add_parser("reject")
    reject.add_argument("pattern_id")
    export = kb_sub.add_parser("export")
    export.add_argument("--out", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    service = _service(args)

    if args.command == "analyze":
        result = service.analyze(args.text, source=args.source)
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
        return 0 if result.verdict == "no" else 2

    if args.command == "analyze-process":
        result = service.analyze_process(
            parent_name=args.parent,
            process_name=args.name,
            command_line=args.command_line,
        )
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
        return 0 if result.verdict == "no" else 2

    if args.command == "watch":
        watch_clipboard = args.clipboard or not args.processes
        watch_processes = args.processes or not args.clipboard
        if sys.platform != "win32":
            print("Live clipboard and process watching is implemented for Windows.", file=sys.stderr)
        print("Watching locally. Clipboard clearing is", "ON" if args.clear_clipboard else "OFF")
        try:
            service.watch(
                clipboard=watch_clipboard,
                processes=watch_processes,
                interval=args.interval,
            )
        except KeyboardInterrupt:
            print("Stopped.")
        return 0

    if args.command == "status":
        print(json.dumps(service.status(), ensure_ascii=False, indent=2))
        return 0

    if args.command == "kb":
        if args.kb_command == "list":
            rows = service.knowledge_base.list_patterns(args.status)
            print(json.dumps(rows, ensure_ascii=False, indent=2))
            return 0
        if args.kb_command == "approve":
            print(json.dumps(service.review(args.pattern_id, approve=True), ensure_ascii=False, indent=2))
            return 0
        if args.kb_command == "reject":
            print(json.dumps(service.review(args.pattern_id, approve=False), ensure_ascii=False, indent=2))
            return 0
        if args.kb_command == "export":
            path = service.export_knowledge_base(Path(args.out))
            print(str(path))
            return 0
    parser.error("unknown command")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
