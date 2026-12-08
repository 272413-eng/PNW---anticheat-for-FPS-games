"""Repeat the verified native CS2 pilot using the already downloaded tools."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
CLIENT = ROOT / 'data/cs2-archive/1.39.8.3'
HLAE = ROOT / 'vendor/hlae-2.153.1'
DEMO = ROOT / ('data/full_demo_pilot/demos/'
               'g161-n-20240103233204733122351_de_dust2/'
               'g161-n-20240103233204733122351_de_dust2.dem')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path,
                        default=ROOT / 'data/render-pilot/xguardian-native-repeat.mp4')
    parser.add_argument('--fps', type=int, default=16,
                        help='Native render frames per second (1–240; default 16).')
    parser.add_argument('--image-format', choices=('tga', 'jpg'), default='tga')
    parser.add_argument('--width', type=int, default=1280)
    parser.add_argument('--height', type=int, default=720)
    args = parser.parse_args()
    if any(n <= 0 or n % 2 for n in (args.width, args.height)):
        parser.error('H.264 yuv420p requires positive even dimensions.')
    if not 1 <= args.fps <= 240:
        parser.error('--fps must be between 1 and 240')
    frame_count = args.fps * 10
    movie_name = f'pnw_native_13983_{args.fps}fps_{args.image_format}'
    if args.output.exists():
        raise SystemExit('Output already exists; choose another --output file.')
    for file in (DEMO, HLAE / 'HLAE.exe', HLAE / 'x64/AfxHookSource2.dll',
                 CLIENT / 'game/csgo/csdm/bin/server.dll'):
        if not file.is_file():
            raise SystemExit(f'Required local file missing: {file}')

    # The December 2023 plugin uses a flat action array, unlike current versions.
    actions = [
        (128, 'demo_gototick 16900'),
        (17000, 'sv_cheats 1'), (17000, 'spec_show_xray 0'),
        (17000, 'engine_no_focus_sleep 0'), (17000, 'snd_mute_losefocus 0'),
        (17000, 'spec_mode 1'), (17000, 'spec_player 2'),
        (17000, f'host_framerate {args.fps}'),
        (17064, f'startmovie {movie_name}' +
         (' jpg wav jpeg_quality 100' if args.image_format == 'jpg' else '')),
        (17704, 'endmovie'), (17768, 'quit'),
    ]
    Path(str(DEMO) + '.json').write_text(
        json.dumps([{'tick':tick, 'cmd':cmd} for tick, cmd in actions], indent=2),
        encoding='utf-8')
    gameinfo = CLIENT / 'game/csgo/gameinfo.gi'
    text = gameinfo.read_text(encoding='utf-8')
    if 'Game\tcsgo/csdm' not in text:
        if 'Game\tcsgo' not in text:
            raise SystemExit('Expected gameinfo search path was not found.')
        gameinfo.write_text(text.replace('Game\tcsgo',
            'Game\tcsgo/csdm\n\t\t\tGame\tcsgo', 1), encoding='utf-8')

    movies = CLIENT / 'game/csgo/csdm/movie'
    previous = set(movies.glob('*'))
    game_args = (f'-insecure -windowed -w {args.width} -h {args.height} -novid -nojoy '
                 '-condebug -conclearlog +fps_max 0 +playdemo "' + DEMO.as_posix() + '"')
    launcher = subprocess.Popen([
        str(HLAE / 'HLAE.exe'), '-customLoader', '-autoStart', '-noGui',
        '-hookDllPath', str(HLAE / 'x64/AfxHookSource2.dll'),
        '-programPath', str(CLIENT / 'game/bin/win64/cs2.exe'),
        '-cmdLine', game_args], cwd=CLIENT / 'game/bin/win64')
    started = time.monotonic()
    raw = None
    while time.monotonic() - started < 120:
        log = CLIENT / 'game/csgo/csdm/console.log'
        text = log.read_text(errors='replace') if log.exists() else ''
        finished = bool(re.search(
            r'Finishing movie:.*' + re.escape(movie_name) +
            rf'.*\[{frame_count} frames @ {args.fps}\.000000', text))
        for folder in set(movies.glob('*')) - previous:
            if finished and len(list(folder.glob(movie_name + '*.' + args.image_format))) == frame_count:
                raw = folder
                break
        if raw is not None:
            break
        if launcher.poll() not in (None, 0):
            raise SystemExit('HLAE launcher failed; inspect its error and game log.')
        time.sleep(0.25)
    if raw is None:
        raise SystemExit('Native render did not finish within 120s. Inspect the game log.')
    time.sleep(1)  # Allow endmovie to close the audio file.
    import imageio_ffmpeg
    args.output.parent.mkdir(parents=True, exist_ok=True)
    encode_started = time.monotonic()
    subprocess.run([
        imageio_ffmpeg.get_ffmpeg_exe(), '-hide_banner', '-nostdin',
        '-framerate', str(args.fps), '-start_number', '0', '-i',
        str(raw / (movie_name + '%04d.' + args.image_format)), '-i',
        str(raw / (movie_name + '.wav')), '-frames:v', str(frame_count),
        '-c:v', 'libx264', '-preset', 'fast', '-crf', '18',
        '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '128k',
        '-t', '10', '-movflags', '+faststart', str(args.output)], check=True)
    args.output.with_suffix('.render.json').write_text(json.dumps({
        'method':'native CS2 startmovie; no desktop recording',
        'width':args.width, 'height':args.height, 'fps':args.fps, 'frames':frame_count, 'raw_folder':str(raw),
        'encode_seconds':time.monotonic()-encode_started,
        'launch_through_encode_seconds':time.monotonic()-started,
        'demo':str(DEMO), 'start_tick':17064, 'end_tick':17704,
    }, indent=2), encoding='utf-8')
    args.output.with_suffix('.engine.log').write_bytes(log.read_bytes())
    print(args.output)


if __name__ == '__main__':
    main()
