"""QQ Daddy desktop, project JSON and live ARA command entry points."""
from pathlib import Path
import sys


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parent / 'prism'))
    args = sys.argv[1:]
    if args[:1] and args[0] in ('--mixdown-queue-status','--mixdown-restore-queue','--mixdown-wait-view'):
        from mixdown_view import command
        return command(args)
    if args == ['--daw-mcp']:
        from mcp_hosts import serve
        return serve()
    if args in (['--cubase-mcp'], ['--nuendo-mcp']):
        from daw_mcp import serve
        return serve('Cubase' if args[0] == '--cubase-mcp' else 'Nuendo')
    if args == ['--setup-instrument-remote']:
        from instrument_live import setup_defaults
        setup_defaults()
        return 0
    console = getattr(sys, 'frozen', False) and Path(sys.executable).stem.casefold() == 'qq daddy cli'
    if args[:1] == ['--live-audio']:
        from live_audio import main as live_audio_main
        return live_audio_main(args[1:])
    if args[:1] == ['--prism-reference'] or (args[:1] == ['--recognition-settings'] and len(args)>3 and args[3]=='A'):
        from analysis_lifetime import bind_worker
        bind_worker()
    if args[:1] == ['--recognition-settings']:
        if len(args) not in (6,7):
            return 2
        from score_document import execute
        try:
            execute(dict(op='score.recognize', source=args[1], revision=args[2],
                         take=args[3], profile=args[4], sensitivity=float(args[5]),
                         progress_file=args[6] if len(args)==7 else None))
        except Exception as exc:
            print(str(exc), file=sys.stderr)
            return 1
        return 0
    if args[:1] == ['--prism-reference']:
        if len(args) != 3:
            return 2
        from score_document import execute
        try:
            execute(dict(op='score.reference', source=args[1], revision=args[2], generate_prism_reference=True))
        except Exception as exc:
            print(str(exc), file=sys.stderr)
            return 1
        return 0
    if args[:1] in (['--analyze-audio'], ['--analyze-standalone']):
        import json
        report_progress = args[3:] == ['--progress']
        if len(args) != 3 and not report_progress:
            print('Usage: --analyze-audio INPUT.wav OUTPUT.qqscore [--progress]', file=sys.stderr)
            return 2
        try:
            from transcription import analyze_score
            print(json.dumps(analyze_score(args[1], args[2], report_progress=report_progress,
                                           standalone=args[0]=='--analyze-standalone'),ensure_ascii=True))
        except Exception as exc:
            print(str(exc),file=sys.stderr)
            return 1
        return 0
    if args[:1] == ['--prism-live']:
        from prism_agent import main as live_main
        sys.argv = [sys.argv[0], *args[1:]]
        return live_main()
    if args[:1] == ['--project-api'] or (
            console and
            args and (args[0] == '-' or args[0].lower().endswith('.json'))):
        from project_api import main as project_main
        return project_main(args[1:] if args[0] == '--project-api' else args)
    if args == ['--retire-registered-ace']:
        from legacy_msi import remove_registered
        return remove_registered()
    if args == ['--finish-legacy-upgrade']:
        from legacy_upgrade import finish_install
        return finish_install()
    from app import main as transfer_main
    return transfer_main(allow_gui=not console)


if __name__ == '__main__':
    raise SystemExit(main())
