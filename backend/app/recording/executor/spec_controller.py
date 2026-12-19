import asyncio
import logging
import time
from typing import Optional

from ..models import RecordingSegment

logger = logging.getLogger(__name__)


def obs_spec_slot(segment: RecordingSegment, demo_path: str) -> Optional[int]:
    """Use only the controller resolved from this recording's playback Demo."""
    slot = segment.metadata.get("obs_controller_slot")
    return slot if type(slot) is int and 1 <= slot <= 64 else None

try:
    from ...win_cs2_console import inject_obs_console_sequence as inject_console_sequence
except ImportError:
    def inject_console_sequence(lines): pass

async def spec_player(player_name: str, mode: int = 5) -> None:
    """
    Send spec_mode + spec_player commands to CS2.
    mode: 5 = first-person (POV), 4 = chase/third-person, 1 = free
    """
    # Nicknames are display data, never console commands. Numeric-slot selection
    # remains the normal route (and works for every legal nickname). If an old
    # request has no slot, fail closed for names the console cannot quote safely.
    if not player_name.strip() or any(char in player_name for char in '\x00\r\n;"\\'):
        raise ValueError("此昵称不能用于控制台名称回退；请重新解析 Demo，使用玩家槽位录制。")
    cmds = [f"spec_mode {int(mode)}", f'spec_player "{player_name}"']
    try:
        await asyncio.to_thread(inject_console_sequence, cmds)
    except Exception as e:
        logger.warning("spec_player %s failed: %s", player_name, e)
    # Wait for spec switch to settle
    await asyncio.sleep(0.8)

async def spec_by_slot(slot: int, mode: int = 5, settle: float = 0.8) -> Optional[float]:
    """Return a post-dispatch GSI watermark, or None if delivery failed."""
    cmds = [f"spec_mode {mode}", f"spec_player {int(slot)}"]
    try:
        if not await asyncio.to_thread(inject_console_sequence, cmds):
            return None
    except Exception as e:
        logger.warning("spec_player slot %s failed: %s", slot, e)
        return None
    sent_at = time.monotonic()
    if settle > 0:
        await asyncio.sleep(settle)
    return sent_at
