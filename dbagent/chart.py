def render_ascii_chart(chart, width=40):
    """chart: {"points": [{"label": str, "value": num}, ...], "value_label": str}"""
    if not chart or not chart.get("points"):
        return ""
    points = chart["points"]
    max_value = max((p["value"] for p in points), default=0) or 1
    label_width = min(max((len(p["label"]) for p in points), default=0), 20)

    lines = []
    for p in points:
        label = p["label"][:label_width].ljust(label_width)
        bar_len = int((p["value"] / max_value) * width) if max_value else 0
        bar = "█" * max(bar_len, 1)
        lines.append(f"  {label} | {bar} {p['value']:g}")
    return "\n".join(lines)
