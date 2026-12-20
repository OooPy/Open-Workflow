"""Daily trend helpers. Input profits are already computed by the data owner."""

from statistics import fmean, pstdev

_MIN_TREND_DAYS = 3


def _linear_slope(values: list[float]) -> float | None:
    n = len(values)
    if n < _MIN_TREND_DAYS:
        return None
    xs = list(range(n))
    mean_x = sum(xs) / n
    mean_y = sum(values) / n
    num = sum(((x - mean_x) * (y - mean_y) for x, y in zip(xs, values, strict=False)))
    den = sum((x - mean_x) ** 2 for x in xs)
    if den == 0:
        return 0.0
    return num / den


def _z_score(value: float, mean: float, std: float) -> float:
    if std == 0:
        return 0.0
    return (value - mean) / std


def trend(values, limit):
    if any(v is None for v in values):
        return {
            "日均斜率": None,
            "末日偏离": None,
            "偏离提醒": None,
            "说明": "区间利润不完整",
        }
    slope = _linear_slope(values)
    if slope is None:
        return {
            "日均斜率": None,
            "末日偏离": None,
            "偏离提醒": None,
            "说明": "不足三个连续日",
        }
    previous = values[:-1]
    spread = pstdev(previous)
    z = _z_score(values[-1], fmean(previous), spread) if spread > 0 else None
    return {
        "日均斜率": round(slope, 4),
        "末日偏离": round(z, 4) if z is not None else None,
        "偏离提醒": abs(z) >= limit if z is not None else None,
        "说明": "末日与前期比较" if z is not None else "前期无波动，无法标准化",
    }
