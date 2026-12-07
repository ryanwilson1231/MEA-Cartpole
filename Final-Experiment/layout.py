"""Electrode layout: which electrodes encode, which ones we read.

The array is a 60-3DMEA200/12/80iR-Ti: an 8x8 grid with the four corners
missing, 200 um apart, 12 um TiN tips standing 80 um tall.

Poster layout (Option A):

      col 1  2  3  4  5  6  7  8
  row 1     .  .  .  .  .  .        <- decode UP     (paddle up)
  row 2  .  .  .  .  .  .  .  .     <- decode UP
  row 3  .  .  .  .  .  .  .  .
  row 4  .  .  .  .  .  .  .  .     <- ENCODE band
  row 5  .  .  .  .  .  .  .  .     <- ENCODE band
  row 6  .  .  .  .  .  .  .  .
  row 7  .  .  .  .  .  .  .  .     <- decode DOWN   (paddle down)
  row 8     .  .  .  .  .  .        <- decode DOWN

Both decode regions sit the same distance from the encode band, so neither
action is favoured by geometry.  That is what makes the mirrored-map control
meaningful: if performance survives a flip, it came from the cells.

Grid positions are (row, col), 1-indexed, matching how the array is usually
drawn.  Hardware channel numbers are a different thing entirely -- MCS uses
its own numbering, and CHANNEL_MAP below has to be filled in from the layout
sheet for the specific array before any hardware run.  Nothing here assumes
grid index == channel number.
"""

ROWS = COLS = 8
CORNERS = {(1, 1), (1, 8), (8, 1), (8, 8)}

ENCODE_ROWS = (4, 5)
DECODE_UP_ROWS = (1, 2)
DECODE_DOWN_ROWS = (7, 8)


def all_sites():
    """Every real electrode position, in row-major order. 60 of them."""
    return [(r, c)
            for r in range(1, ROWS + 1)
            for c in range(1, COLS + 1)
            if (r, c) not in CORNERS]


SITES = all_sites()
SITE_INDEX = {site: i for i, site in enumerate(SITES)}
N_SITES = len(SITES)          # 60


def _rows(rows):
    return [s for s in SITES if s[0] in rows]


def encode_pairs():
    """The six vertical stimulation pairs in the centre band.

    One pair is (row 4, col c) together with (row 5, col c).  Columns 2..7 are
    used so the pairs sit away from the array edge, giving six pairs for six
    ball-height levels.
    """
    return [((ENCODE_ROWS[0], c), (ENCODE_ROWS[1], c)) for c in range(2, 8)]


def center_pair():
    """The pair used by the rate and amplitude arms, where position is held
    constant. Column 4 is the middle of the six."""
    return encode_pairs()[2]


def decode_up_sites():
    return _rows(DECODE_UP_ROWS)


def decode_down_sites():
    return _rows(DECODE_DOWN_ROWS)


def decode_indices(mirrored=False):
    """Row indices into a (60, samples) recording for each decode region.

    mirrored=True swaps which region drives which action.  Run half the
    cultures mirrored: if play survives the swap it was not the geometry.
    """
    up = [SITE_INDEX[s] for s in decode_up_sites()]
    down = [SITE_INDEX[s] for s in decode_down_sites()]
    return (down, up) if mirrored else (up, down)


# ---------------------------------------------------------------------------
# Hardware channel numbers.
#
# Fill this in from the MCS layout sheet for the array actually in the rig,
# then set CHANNEL_MAP_CHECKED = True.  run_pong.py refuses to drive hardware
# until that happens, because stimulating the wrong electrodes silently
# produces a believable-looking but meaningless result.
# ---------------------------------------------------------------------------
CHANNEL_MAP = {}          # (row, col) -> hardware channel number
CHANNEL_MAP_CHECKED = False


def to_channel(site):
    if not CHANNEL_MAP_CHECKED:
        raise RuntimeError(
            "layout.CHANNEL_MAP has not been filled in or verified. "
            "Copy the channel numbers from the MCS layout sheet for this "
            "array, then set CHANNEL_MAP_CHECKED = True."
        )
    try:
        return CHANNEL_MAP[site]
    except KeyError:
        raise KeyError(f"no hardware channel recorded for grid site {site}")


def describe():
    """One-line summary, printed at the top of every run."""
    return (f"{N_SITES} sites | encode rows {ENCODE_ROWS} "
            f"({len(encode_pairs())} pairs) | decode up {DECODE_UP_ROWS}, "
            f"down {DECODE_DOWN_ROWS}")


if __name__ == "__main__":
    print(describe())
    assert N_SITES == 60, N_SITES
    pairs = encode_pairs()
    assert len(pairs) == 6
    up, down = decode_indices()
    assert len(up) == 14 and len(down) == 14, (len(up), len(down))
    mup, mdown = decode_indices(mirrored=True)
    assert mup == down and mdown == up
    print("encode pairs:", pairs)
    print("decode up rows -> %d sites, down rows -> %d sites" % (len(up), len(down)))
    print("layout OK")
