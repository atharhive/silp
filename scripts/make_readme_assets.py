"""Write docs/assets/banner.svg: the word Silp, a stepped temple outline turning into scaffold and nodes."""

from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "docs/assets/banner.svg"
AMBER, SLATE, LINE = "#F59E0B", "#0F172A", "#334155"


def temple(cx: float, base: float) -> str:
    """Stepped tiers (a gopuram outline) that become a grid of scaffold poles higher up."""
    parts = []
    w, y = 300.0, base
    for _ in range(7):
        h = 34
        parts.append(
            f'<rect x="{cx - w / 2:.0f}" y="{y - h:.0f}" width="{w:.0f}" height="{h}" fill="none" stroke="{AMBER}" stroke-width="2"/>'
        )
        for k in range(1, int(w // 40)):
            parts.append(
                f'<line x1="{cx - w / 2 + k * 40:.0f}" y1="{y - h:.0f}" x2="{cx - w / 2 + k * 40:.0f}" y2="{y:.0f}" stroke="{LINE}" stroke-width="1.5"/>'
            )
        y -= h
        w -= 38
    parts.append(
        f'<line x1="{cx}" y1="{y:.0f}" x2="{cx}" y2="{y - 26:.0f}" stroke="{AMBER}" stroke-width="3"/>'
    )
    return "\n".join(parts)


def nodes() -> str:
    pts = [(760, 120), (860, 200), (960, 140), (1060, 230), (1160, 160), (900, 300), (1100, 320)]
    edges = [(0, 1), (1, 2), (2, 3), (3, 4), (1, 5), (3, 6), (5, 6)]
    out = [
        f'<line x1="{pts[a][0]}" y1="{pts[a][1]}" x2="{pts[b][0]}" y2="{pts[b][1]}" stroke="{LINE}" stroke-width="2"/>'
        for a, b in edges
    ]
    out += [
        f'<circle cx="{x}" cy="{y}" r="7" fill="{SLATE}" stroke="{AMBER}" stroke-width="2.5"/>'
        for x, y in pts
    ]
    return "\n".join(out)


svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="400" viewBox="0 0 1280 400" role="img" aria-label="Silp">
<rect width="1280" height="400" fill="{SLATE}"/>
{nodes()}
{temple(560, 360)}
<text x="70" y="215" font-family="Inter, 'Helvetica Neue', Arial, sans-serif" font-size="150" font-weight="800" letter-spacing="-4" fill="#F8FAFC">Silp</text>
<text x="76" y="268" font-family="Inter, 'Helvetica Neue', Arial, sans-serif" font-size="26" fill="{AMBER}">The procurement teammate your whole site crew shares.</text>
</svg>
"""
OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(svg, encoding="utf-8")
print(f"wrote {OUT}")
