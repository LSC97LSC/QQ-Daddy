"""Read QQ Daddy's Cubase mapped instrument, with no configure, set or playback."""
import argparse
import json
import sys

from create_and_verify import backend, call, require


def inspect_bank(query, offset=0, all_pages=False):
    info = query(op='instrument.live.status', host='Cubase')
    require(info.get('configured'), '未配置。按专题第 2 节检查已有端口和脚本，勿自动覆盖旧脚本。')
    require(info.get('rx_visible') and info.get('tx_visible'), '收发端口缺失或重名。核对端口名、方向及宿主启动顺序。')
    require(not info.get('detail'), str(info.get('detail')))
    require(info.get('host_ack'), '未收到 Cubase 回复。检查脚本是否已加载。')
    require(info.get('profile') == 'cubase_mapped', '当前不是兼容映射。支持直读实例的宿主请先查 MCP host_status。')
    require(info.get('mapping_active'), '请在 MIDI Remote 管理器启用映射。')
    require(info.get('track') and info.get('plugin'), '请确认当前选中的乐器轨和已加载音源。')
    target = None
    rows = []
    first = offset
    w = info.get('automation_write')
    while True:
        page = query(op='instrument.live.parameters', host='Cubase', offset=offset)
        require(page.get('profile') == 'cubase_mapped' and page.get('target')
                and page.get('track') == info['track'] and page.get('plugin') == info['plugin']
                and (target is None or target == page['target']),
                '选区、实例或映射已改变。本次结果已弃用，稳定后从头读取。')
        target = page['target']
        require(page.get('automation_write') == w, '自动化状态改变。请重新核对。')
        require(page.get('capacity') == 256 and isinstance(page.get('parameters'), list),
                '映射页格式不符。请检查程序和脚本版本。')
        seen = set()
        for item in page['parameters']:
            i = item['index']
            require(type(i) is int and offset <= i < min(256, offset+8) and i not in seen,
                    '槽位越界或重复，弃用结果。')
            seen.add(i)
            rows.append(item)
        nxt = page.get('next_offset')
        require(nxt == (offset+8 if offset+8 < 256 else None), '翻页中断，弃用不完整的结果。')
        if not all_pages or nxt is None:
            break
        offset = nxt
    return dict(scope='mapped_read_only', track=info['track'], plugin=info['plugin'],
                version_verified=info.get('version_verified', False), automation_write=w,
                start_offset=first, next_offset=nxt, parameters=rows,
                display_unconfirmed_count=sum(bool(row.get('display_unconfirmed')) for row in rows),
                parameter_identity_verified=False, disk_verified=False,
                note='只列已返回的映射槽位。不能据此认定实际旋钮或预置。写入前另查当前页。')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--cli', help='Path to the matching QQ Daddy CLI')
    scope = ap.add_mutually_exclusive_group()
    scope.add_argument('--offset', type=int, default=0, help='First mapped position (0..255)')
    scope.add_argument('--all', action='store_true', help='Read up to 32 pages. Discard if the selection changes.')
    args = ap.parse_args()
    if not 0 <= args.offset < 256:
        ap.error('offset must be 0..255')
    cli = backend(args.cli, False)
    return inspect_bank(lambda **request: call(cli, **request), args.offset, args.all)


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    try:
        print(json.dumps(main(), ensure_ascii=False, indent=2))
    except Exception as exc:
        print(json.dumps(dict(error=str(exc)), ensure_ascii=False))
        sys.exit(1)

