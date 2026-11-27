"""Command line entry point: ``calibrate`` and ``check``.

Exit codes are part of the interface: 0 一致, 1 不符, 2 偏移 or 无法判定,
3 usage or endpoint error.  The runtime dependency set is httpx only, so the
argument parsing here is stdlib argparse.
"""

from __future__ import annotations

import argparse
import sys
from typing import Callable
from urllib.parse import urlsplit

from . import __version__
from .battery import (
    FAMILIES,
    ProbeSpec,
    build_probes,
    detect_vendor,
    run_battery,
    vendor,
)
from .compare import MIN_BANDS, compare, observe
from .fingerprint import (
    Fingerprint,
    ProfileError,
    analyze,
    build_profile,
    load_profile,
    save_profile,
)
from .report import render_calibration, render_card, render_json
from .transport import DEFAULT_TIMEOUT, Transport, TransportError

EXIT_USAGE = 3


class UsageError(RuntimeError):
    """Bad arguments or an unusable endpoint model id."""


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # argparse exits 2 by default
        raise UsageError(message)


def _build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="whosemodel",
        description="用四组探针对比中转端点和官方端点，输出一张带阈值与盲区的身份卡。",
    )
    parser.add_argument("--version", action="version", version=f"whosemodel {__version__}")
    subparsers = parser.add_subparsers(dest="command")

    calibrate = subparsers.add_parser("calibrate", help="在官方端点上采集参考档案")
    _add_endpoint_args(calibrate)
    calibrate.add_argument("-o", "--output", required=True, help="档案写入路径，父目录会自动创建")
    calibrate.set_defaults(handler=_calibrate)

    check = subparsers.add_parser("check", help="核对一个声明模型 id 的端点")
    _add_endpoint_args(check)
    check.add_argument("--profile", required=True, help="calibrate 生成的参考档案")
    check.add_argument("--json", action="store_true", help="输出同一张卡片的 JSON 形式")
    check.set_defaults(handler=_check)
    return parser


def _add_endpoint_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--base-url", required=True, help="OpenAI 兼容 base_url，例如 https://api.deepseek.com")
    parser.add_argument("--key", required=True, help="API key（只作为 Bearer 头发送）")
    parser.add_argument("--model", required=True, help="声明/校准的模型 id")
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        help=f"单次请求超时秒数（默认 {DEFAULT_TIMEOUT:g}，不重试）",
    )


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except UsageError as exc:
        print(f"whosemodel: {exc}", file=sys.stderr)
        print("whosemodel --help 查看用法", file=sys.stderr)
        return EXIT_USAGE

    if not getattr(args, "command", None):
        parser.print_help()
        return EXIT_USAGE

    try:
        return int(args.handler(args))
    except (UsageError, TransportError, ProfileError, OSError) as exc:
        print(f"whosemodel: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except KeyboardInterrupt:
        print("whosemodel: 已中断", file=sys.stderr)
        return 130


def app() -> None:
    raise SystemExit(main())


def _calibrate(args: argparse.Namespace) -> int:
    _require_http_url(args.base_url)
    vendor_key = detect_vendor(args.model)
    vendor_info = vendor(vendor_key)
    resolved_model = args.model
    id_source = "user"

    with _transport(args) as transport:
        if vendor_info.models_endpoint:
            served = transport.list_models()
            if served is None:
                print(
                    f"whosemodel: {vendor_info.label} 的 GET /models 不可用，"
                    "按传入 id 记录（id_source: user）",
                    file=sys.stderr,
                )
            else:
                requested = args.model.lower()
                match = next((item for item in served if item.lower() == requested), None)
                if match is None:
                    raise UsageError(
                        f"服务端模型列表里没有「{args.model}」；可用 id：{', '.join(served) or '（空）'}"
                    )
                resolved_model = match
                id_source = "server"

        probes = build_probes(vendor_key)
        first = _run_analysis(transport, resolved_model, probes, vendor_key, id_source, "第 1 次")
        second = _run_analysis(transport, resolved_model, probes, vendor_key, id_source, "第 2 次")

    observed = observe(first.families, second.families)
    measured_noise = {item.family: item.value for item in observed if item.value is not None}
    bands = {
        family: max(float(measured_noise.get(family, 0.0)), MIN_BANDS[family])
        for family in FAMILIES
    }
    profile = build_profile(
        run_a=first,
        run_b=second,
        noise_floor=bands,
        requested_model=args.model,
        thinking_optin=vendor_info.thinking_optin,
    )
    save_profile(args.output, profile)
    print(render_calibration(profile, path=args.output))
    return 0


def _check(args: argparse.Namespace) -> int:
    _require_http_url(args.base_url)
    profile = load_profile(args.profile)
    probes = build_probes(profile.vendor, profile.control_tokens)
    with _transport(args) as transport:
        target = _run_analysis(
            transport, args.model, probes, detect_vendor(args.model), "claim", "目标端点"
        )

    card = compare(
        profile,
        target,
        claim=args.model,
        endpoint_host=_endpoint_host(args.base_url),
        tool_version=__version__,
    )
    print(render_json(card) if args.json else render_card(card))
    return card.exit_code


# -- helpers --------------------------------------------------------------


def _transport(args: argparse.Namespace) -> Transport:
    if args.timeout <= 0:
        raise UsageError("--timeout 需要正数秒")
    return Transport(args.base_url, args.key, timeout=args.timeout)


def _run_analysis(
    transport: Transport,
    model: str,
    probes: list[ProbeSpec],
    vendor_key: str,
    id_source: str,
    label: str,
) -> Fingerprint:
    progress = _progress(f"{label}探针")
    measurements = run_battery(transport, model, probes, progress=progress)
    return analyze(measurements, model_id=model, vendor=vendor_key, id_source=id_source)


def _progress(label: str) -> Callable[[int, int], None] | None:
    if not sys.stderr.isatty():
        return None

    def update(done: int, total: int) -> None:
        print(f"\r{label} {done}/{total}", end="", file=sys.stderr, flush=True)
        if done == total:
            print(file=sys.stderr)

    return update


def _require_http_url(base_url: str) -> None:
    parts = urlsplit(base_url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise UsageError(f"--base-url 需要完整的 http(s) 地址，收到「{base_url}」")


def _endpoint_host(base_url: str) -> str:
    return urlsplit(base_url).netloc or base_url


if __name__ == "__main__":
    app()
