"""Media category: image filters, drawn scene cards, media info, video tools.

Filters/scenes are original Pillow work (core.image_utils). Video commands
shell out to ffmpeg/ffprobe with input/duration/output caps; if ffmpeg is
not installed they say so instead of failing silently. User URLs always go
through the SSRF guard; nothing is fetched from private/local hosts.
"""
from __future__ import annotations

import asyncio
import io
import json
import random
import shutil
import tempfile
from pathlib import Path

import discord
from discord.ext import commands
from PIL import Image

from core import image_utils, utils
from core.factory import hybrid_group
from core.http import HttpError, fetch_bytes, guard_public_url

CD = commands.cooldown(1, 8, commands.BucketType.user)
MAX_VIDEO_BYTES = 20 * 1024 * 1024
MAX_OUTPUT_BYTES = 24 * 1024 * 1024
MAX_DURATION = 60.0
FFMPEG_TIMEOUT = 120
_FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

# filter name -> description (static Pillow filters via image_utils.apply_filter)
STATIC_FILTERS = {
    "ahshit": "Add the 'ah shit, here we go again' caption",
    "blur": "Gaussian blur",
    "caption": "Add a caption (text)",
    "deepfry": "Deep-fried look",
    "fisheye": "Fisheye warp",
    "flip": "Mirror horizontally",
    "ghost": "Ghost double-exposure",
    "grayscale": "Black and white",
    "invert": "Invert colours",
    "meme": "Meme text: top | bottom",
    "motivate": "Motivational poster frame (text)",
    "paint": "Painted look",
    "pixelate": "Pixelate",
    "rotate": "Rotate 90 degrees",
    "swirl": "Swirl warp",
    "zoomblur": "Zoom blur",
}
ANIMATED_FILTERS = {
    "globe": "Spinning-globe squeeze (animated GIF)",
    "rainbow": "Rainbow hue cycle (animated GIF)",
    "spin": "Spin the image (animated GIF)",
}
MAKESWEET = {
    "backtattoo": "Back tattoo scene", "billboard": "Billboard scene",
    "book": "Book cover scene", "circuitboard": "Circuit board scene",
    "flag": "Flag scene", "flag2": "Flag scene (variant 2)",
    "fortunecookie": "Fortune cookie scene", "heartlocket": "Heart locket scene",
    "rubiks": "Rubik's cube scene", "toaster": "Toaster scene",
    "valentine": "Valentine card scene",
}
_VIDEO_EXTS = {"mp4", "mov", "webm", "mkv", "gif", "avi", "m4v"}


async def _group_help(ctx: commands.Context, group) -> None:
    if ctx.invoked_subcommand is None:
        names = ", ".join(f"`/{c.qualified_name}`" for c in group.commands)
        await utils.reply(ctx, embed=utils.make_embed(
            ctx.bot, ctx.author.id, f"/{group.qualified_name}",
            f"Pick a subcommand:\n{names}"))


async def _load(ctx, attachment, url, user) -> Image.Image:
    raw = await utils.get_image_bytes(ctx, attachment, url, user)
    return await asyncio.to_thread(image_utils.load_image, raw)


async def _send_image(ctx, img: Image.Image, title: str, filename: str = "media.png",
                      fmt: str = "PNG", **save_kw):
    embed = utils.make_embed(ctx.bot, ctx.author.id, title)
    embed.set_image(url=f"attachment://{filename}")
    await utils.reply(ctx, embed=embed,
                      file=utils.pil_to_file(img, filename, fmt=fmt, **save_kw))


class MediaCog(commands.Cog):
    category = "Media"

    def __init__(self, bot):
        self.bot = bot

    @hybrid_group(name="filters", description="Image filters (attachment, URL, user or your avatar)")
    async def filters(self, ctx: commands.Context):
        await _group_help(ctx, self.filters)

    @hybrid_group(name="makesweet", description="Put an image into a drawn scene card")
    async def makesweet(self, ctx: commands.Context):
        await _group_help(ctx, self.makesweet)

    @hybrid_group(name="media", description="Media utilities")
    async def media(self, ctx: commands.Context):
        await _group_help(ctx, self.media)

    @hybrid_group(name="video", description="Video tools via ffmpeg (attachment or public URL)")
    async def video(self, ctx: commands.Context):
        await _group_help(ctx, self.video)

    # ------------------------------------------------------------ media info
    @media.command(name="info", description="Format, size and dimensions of an image/video")
    @CD
    async def media_info(self, ctx: commands.Context,
                         attachment: discord.Attachment | None = None,
                         url: str = "", user: discord.User | None = None):
        await utils.defer(ctx)
        try:
            raw = await utils.get_image_bytes(ctx, attachment, url, user)
        except HttpError as exc:
            await utils.error(ctx, str(exc))
            return
        embed = utils.make_embed(ctx.bot, ctx.author.id, "ℹ️ Media info")
        embed.add_field(name="File size", value=f"{len(raw) / 1024:.1f} KB")
        try:
            img = await asyncio.to_thread(Image.open, io.BytesIO(raw))
            img.load()
        except Exception:
            img = None
        if img is not None:
            embed.add_field(name="Type", value=f"Image ({img.format or 'unknown'})")
            embed.add_field(name="Dimensions", value=f"{img.width}×{img.height}")
            embed.add_field(name="Mode", value=img.mode)
            frames = getattr(img, "n_frames", 1)
            if frames and frames > 1:
                embed.add_field(name="Frames", value=str(frames))
            await utils.reply(ctx, embed=embed)
            return
        probe = await _ffprobe_bytes(raw)
        if not probe:
            await utils.error(ctx, "That file is not a readable image or video"
                                   + ("." if shutil.which("ffprobe")
                                      else " (ffprobe is not installed for video info)."))
            return
        stream = next((s for s in probe.get("streams", [])
                       if s.get("codec_type") == "video"), {})
        fmt = probe.get("format") or {}
        embed.add_field(name="Type", value=f"Video ({fmt.get('format_name', 'unknown')})")
        if stream.get("width"):
            embed.add_field(name="Dimensions",
                            value=f"{stream['width']}×{stream.get('height', '?')}")
        if stream.get("codec_name"):
            embed.add_field(name="Codec", value=str(stream["codec_name"]))
        if fmt.get("duration"):
            embed.add_field(name="Duration",
                            value=utils.human_duration(float(fmt["duration"])))
        await utils.reply(ctx, embed=embed)

    # ------------------------------------------------------------ video core
    async def _video_bytes(self, ctx, attachment, url) -> tuple[bytes, str]:
        att = attachment
        if att is None and ctx.message and ctx.message.attachments:
            att = ctx.message.attachments[0]
        if att is not None:
            if att.size > MAX_VIDEO_BYTES:
                raise HttpError("Video is too large (max 20 MB).")
            ext = Path(att.filename or "").suffix.lower().lstrip(".")
            return await att.read(), ext if ext in _VIDEO_EXTS else "mp4"
        if url:
            await guard_public_url(url)
            ext = Path(url.split("?")[0]).suffix.lower().lstrip(".")
            return (await fetch_bytes(url, max_bytes=MAX_VIDEO_BYTES, timeout=30),
                    ext if ext in _VIDEO_EXTS else "mp4")
        raise HttpError("Attach a video file or give a public video URL.")

    async def _run_video(self, ctx, attachment, url, build, out_name="video.mp4"):
        """build(in_path, out_path, probe, tmpdir) -> argv list (ffmpeg args after
        the binary) or list of argv lists to run in order. Sends out_path."""
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            await utils.error(ctx, "ffmpeg is not installed on the bot host, so video "
                                   "commands are unavailable. Install ffmpeg and restart.")
            return
        await utils.defer(ctx)
        try:
            raw, ext = await self._video_bytes(ctx, attachment, url)
        except HttpError as exc:
            await utils.error(ctx, str(exc))
            return
        with tempfile.TemporaryDirectory(prefix="fery-video-") as tmp:
            tmpdir = Path(tmp)
            in_path = tmpdir / f"input.{ext}"
            out_path = tmpdir / out_name
            in_path.write_bytes(raw)
            probe = await _ffprobe_path(in_path)
            if probe is None:
                await utils.error(ctx, "That file could not be read as a video.")
                return
            duration = float((probe.get("format") or {}).get("duration") or 0)
            if duration > MAX_DURATION:
                await utils.error(ctx, f"Video is too long (max {int(MAX_DURATION)}s, "
                                       f"yours is {utils.human_duration(duration)}).")
                return
            try:
                jobs = build(in_path, out_path, probe, tmpdir)
            except ValueError as exc:
                await utils.error(ctx, str(exc))
                return
            if jobs and isinstance(jobs[0], str):
                jobs = [jobs]
            for argv in jobs:
                if callable(argv):  # lazy job, built after earlier jobs ran
                    argv = argv()
                    if argv is None:
                        await utils.error(ctx, "ffmpeg could not process that video.")
                        return
                ok, err = await _run_ffmpeg(argv)
                if not ok:
                    await utils.error(ctx, f"ffmpeg failed: {utils.truncate(err, 300)}")
                    return
            if not out_path.exists() or out_path.stat().st_size == 0:
                await utils.error(ctx, "ffmpeg produced no output for that video.")
                return
            if out_path.stat().st_size > MAX_OUTPUT_BYTES:
                await utils.error(ctx, "Result is over 24 MB and cannot be uploaded; "
                                       "try a shorter/smaller video.")
                return
            embed = utils.make_embed(ctx.bot, ctx.author.id, "🎬 Done")
            await utils.reply(ctx, embed=embed,
                              file=discord.File(str(out_path), filename=out_name))

    @video.command(name="caption", description="Burn a caption into a video")
    @CD
    async def video_caption(self, ctx: commands.Context,
                            attachment: discord.Attachment | None = None,
                            url: str = "", *, text: str = ""):
        if not text.strip():
            await utils.error(ctx, "Give caption text, e.g. `/video caption text:hello`.")
            return

        def build(inp, out, probe, tmpdir):
            textfile = tmpdir / "caption.txt"
            textfile.write_text(text.strip()[:200], encoding="utf-8")
            font = f"fontfile={_FONT}:" if Path(_FONT).exists() else ""
            draw = (f"drawtext={font}textfile={textfile}:fontsize=h/14:fontcolor=white:"
                    "borderw=3:bordercolor=black:x=(w-text_w)/2:y=h-text_h-24")
            return ["-i", str(inp), "-vf", draw, "-c:a", "copy", str(out)]

        await self._run_video(ctx, attachment, url, build)

    @video.command(name="crop", description="Center-crop a video (0 = square crop)")
    @CD
    async def video_crop(self, ctx: commands.Context,
                         attachment: discord.Attachment | None = None,
                         url: str = "", width: int = 0, height: int = 0):
        def build(inp, out, probe, tmpdir):
            stream = _video_stream(probe)
            sw, sh = int(stream.get("width") or 0), int(stream.get("height") or 0)
            w = min(width, sw) if width > 0 else min(sw, sh)
            h = min(height, sh) if height > 0 else min(sw, sh)
            w, h = max(2, w - w % 2), max(2, h - h % 2)
            return ["-i", str(inp), "-vf", f"crop={w}:{h}", "-c:a", "copy", str(out)]

        await self._run_video(ctx, attachment, url, build)

    @video.command(name="gif", description="Convert a video to an animated GIF")
    @CD
    async def video_gif(self, ctx: commands.Context,
                        attachment: discord.Attachment | None = None,
                        url: str = "", fps: int = 12, width: int = 480):
        fps = min(24, max(1, fps))
        width = min(720, max(64, width))

        def build(inp, out, probe, tmpdir):
            palette = tmpdir / "palette.png"
            vf = f"fps={fps},scale={width}:-1:flags=lanczos"
            return [["-i", str(inp), "-vf", f"{vf},palettegen", str(palette)],
                    ["-i", str(inp), "-i", str(palette), "-lavfi",
                     f"{vf} [x]; [x][1:v] paletteuse", str(out)]]

        await self._run_video(ctx, attachment, url, build, out_name="video.gif")

    @video.command(name="resize", description="Resize a video to a width (keeps aspect)")
    @CD
    async def video_resize(self, ctx: commands.Context,
                           attachment: discord.Attachment | None = None,
                           url: str = "", width: int = 640):
        width = min(1920, max(64, width))
        width -= width % 2

        def build(inp, out, probe, tmpdir):
            return ["-i", str(inp), "-vf", f"scale={width}:-2", "-c:a", "copy", str(out)]

        await self._run_video(ctx, attachment, url, build)

    @video.command(name="reverse", description="Play a video backwards")
    @CD
    async def video_reverse(self, ctx: commands.Context,
                            attachment: discord.Attachment | None = None,
                            url: str = ""):
        def build(inp, out, probe, tmpdir):
            if _has_audio(probe):
                return ["-i", str(inp), "-vf", "reverse", "-af", "areverse", str(out)]
            return ["-i", str(inp), "-vf", "reverse", "-an", str(out)]

        await self._run_video(ctx, attachment, url, build)

    @video.command(name="rotate", description="Rotate a video (90/180/270 or any degrees)")
    @CD
    async def video_rotate(self, ctx: commands.Context,
                           attachment: discord.Attachment | None = None,
                           url: str = "", degrees: int = 90):
        def build(inp, out, probe, tmpdir):
            deg = degrees % 360
            vf = {90: "transpose=1", 180: "hflip,vflip", 270: "transpose=2"}.get(
                deg, f"rotate={deg}*PI/180:ow=rotw({deg}*PI/180):oh=roth({deg}*PI/180)"
                     ",scale=trunc(iw/2)*2:trunc(ih/2)*2")
            return ["-i", str(inp), "-vf", vf, "-c:a", "copy", str(out)]

        await self._run_video(ctx, attachment, url, build)

    @video.command(name="scramble", description="Shuffle a video's 1-second segments")
    @CD
    async def video_scramble(self, ctx: commands.Context,
                             attachment: discord.Attachment | None = None,
                             url: str = ""):
        def build(inp, out, probe, tmpdir):
            duration = float((probe.get("format") or {}).get("duration") or 0)
            if duration < 2:
                raise ValueError("Video needs to be at least 2 seconds to scramble.")
            audio = ["-c:a", "aac"] if _has_audio(probe) else ["-an"]
            split = ["-i", str(inp), "-c:v", "libx264", "-preset", "veryfast",
                     "-sc_threshold", "0",
                     "-force_key_frames", "expr:gte(t,n_forced*1)",
                     *audio, "-f", "segment", "-segment_time", "1",
                     "-reset_timestamps", "1", str(tmpdir / "seg%03d.mp4")]

            def join():  # built after the split job has run
                segments = sorted(tmpdir.glob("seg*.mp4"))
                if len(segments) < 2:
                    return None
                random.shuffle(segments)
                listing = tmpdir / "concat.txt"
                listing.write_text("".join(f"file '{s.name}'\n" for s in segments))
                return ["-f", "concat", "-safe", "0", "-i", str(listing),
                        "-c", "copy", str(out)]

            return [split, join]

        await self._run_video(ctx, attachment, url, build)

    @video.command(name="speed", description="Change video speed (0.25x - 4x)")
    @CD
    async def video_speed(self, ctx: commands.Context,
                          attachment: discord.Attachment | None = None,
                          url: str = "", factor: float = 2.0):
        factor = min(4.0, max(0.25, factor or 1.0))

        def build(inp, out, probe, tmpdir):
            args = ["-i", str(inp), "-vf", f"setpts=PTS/{factor}"]
            if _has_audio(probe):
                # atempo only accepts 0.5-2.0 per stage; chain for extremes.
                stages, remaining = [], factor
                while remaining > 2.0:
                    stages.append("atempo=2.0")
                    remaining /= 2.0
                while remaining < 0.5:
                    stages.append("atempo=0.5")
                    remaining /= 0.5
                stages.append(f"atempo={remaining:.4f}")
                args += ["-af", ",".join(stages)]
            else:
                args += ["-an"]
            return [*args, str(out)]

        await self._run_video(ctx, attachment, url, build)


def _video_stream(probe: dict) -> dict:
    return next((s for s in probe.get("streams", [])
                 if s.get("codec_type") == "video"), {})


def _has_audio(probe: dict) -> bool:
    return any(s.get("codec_type") == "audio" for s in probe.get("streams", []))


async def _ffprobe_path(path: Path) -> dict | None:
    if not shutil.which("ffprobe"):
        return None
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffprobe", "-v", "error", "-show_format", "-show_streams",
            "-of", "json", str(path),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=30)
        data = json.loads(out or b"{}")
        return data if _video_stream(data) else None
    except Exception:
        return None


async def _ffprobe_bytes(raw: bytes) -> dict | None:
    with tempfile.TemporaryDirectory(prefix="fery-probe-") as tmp:
        path = Path(tmp) / "input.bin"
        path.write_bytes(raw)
        return await _ffprobe_path(path)


async def _run_ffmpeg(argv: list[str]) -> tuple[bool, str]:
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-y", "-v", "error", *argv,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    try:
        _, err = await asyncio.wait_for(proc.communicate(), timeout=FFMPEG_TIMEOUT)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return False, f"timed out after {FFMPEG_TIMEOUT}s"
    if proc.returncode != 0:
        tail = (err or b"").decode("utf-8", "replace").strip().splitlines()
        return False, tail[-1] if tail else f"exit code {proc.returncode}"
    return True, ""


# ------------------------------------------------- generated filter commands
def _make_filter(name: str, animated: bool):
    @CD
    async def callback(self: MediaCog, ctx: commands.Context,
                       attachment: discord.Attachment | None = None,
                       url: str = "", user: discord.User | None = None,
                       *, text: str = ""):
        await utils.defer(ctx)
        try:
            img = await _load(ctx, attachment, url, user)
        except HttpError as exc:
            await utils.error(ctx, str(exc))
            return
        except Exception:
            await utils.error(ctx, "That is not a readable image.")
            return
        if animated:
            frames = await asyncio.to_thread(image_utils.animated_frames, img, name)
            embed = utils.make_embed(ctx.bot, ctx.author.id, f"🎞️ {name}")
            embed.set_image(url=f"attachment://{name}.gif")
            buf = io.BytesIO()
            frames[0].save(buf, format="GIF", save_all=True,
                           append_images=frames[1:], duration=70, loop=0)
            buf.seek(0)
            await utils.reply(ctx, embed=embed,
                              file=discord.File(buf, filename=f"{name}.gif"))
            return
        out = await asyncio.to_thread(image_utils.apply_filter, img, name, text.strip())
        await _send_image(ctx, out, f"🎨 {name}", filename=f"{name}.png")

    callback.__name__ = f"filter_{name}"
    callback.__qualname__ = f"MediaCog.filter_{name}"
    return callback


for _name, _desc in {**STATIC_FILTERS, **ANIMATED_FILTERS}.items():
    setattr(MediaCog, f"filter_{_name}",
            MediaCog.filters.command(name=_name, description=_desc)(
                _make_filter(_name, _name in ANIMATED_FILTERS)))


def _make_scene(name: str):
    @CD
    async def callback(self: MediaCog, ctx: commands.Context,
                       attachment: discord.Attachment | None = None,
                       url: str = "", user: discord.User | None = None,
                       *, text: str = ""):
        await utils.defer(ctx)
        try:
            img = await _load(ctx, attachment, url, user)
        except HttpError as exc:
            await utils.error(ctx, str(exc))
            return
        except Exception:
            await utils.error(ctx, "That is not a readable image.")
            return
        label = text.strip() or name.replace("2", " 2").title()
        out = await asyncio.to_thread(image_utils.scene_image, img, name, label)
        await _send_image(ctx, out, f"🖼️ {label}", filename=f"{name}.png")

    callback.__name__ = f"makesweet_{name}"
    callback.__qualname__ = f"MediaCog.makesweet_{name}"
    return callback


for _name, _desc in MAKESWEET.items():
    setattr(MediaCog, f"makesweet_{_name}",
            MediaCog.makesweet.command(name=_name, description=_desc)(
                _make_scene(_name)))


async def setup(bot):
    cog = MediaCog(bot)
    for cmd in cog.walk_commands():
        if cmd.cog is None:
            cmd.cog = cog
    await bot.add_cog(cog)
