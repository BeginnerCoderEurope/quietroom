"""Shared 2D/3D room geometry helpers used across perception/, meshing/, and optimization/."""


def polygon_signed_area(pts: list[list[float]]) -> float:
    area = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        area += x1 * y2 - x2 * y1
    return 0.5 * area


def segments_intersect(p1, p2, p3, p4) -> bool:
    def orient(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    def on_seg(a, b, c):
        return (
            min(a[0], b[0]) - 1e-9 <= c[0] <= max(a[0], b[0]) + 1e-9
            and min(a[1], b[1]) - 1e-9 <= c[1] <= max(a[1], b[1]) + 1e-9
        )

    o1, o2 = orient(p1, p2, p3), orient(p1, p2, p4)
    o3, o4 = orient(p3, p4, p1), orient(p3, p4, p2)
    if (o1 > 1e-9 and o2 < -1e-9 or o1 < -1e-9 and o2 > 1e-9) and (
        o3 > 1e-9 and o4 < -1e-9 or o3 < -1e-9 and o4 > 1e-9
    ):
        return True
    if abs(o1) <= 1e-9 and on_seg(p1, p2, p3):
        return True
    if abs(o2) <= 1e-9 and on_seg(p1, p2, p4):
        return True
    if abs(o3) <= 1e-9 and on_seg(p3, p4, p1):
        return True
    if abs(o4) <= 1e-9 and on_seg(p3, p4, p2):
        return True
    return False


def point_in_polygon(x: float, y: float, poly: list[list[float]], tol: float = 1e-6) -> bool:
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        cross = abs((x - x1) * (y2 - y1) - (y - y1) * (x2 - x1))
        seg_len = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
        if seg_len > 0 and cross / seg_len <= tol:
            if min(x1, x2) - tol <= x <= max(x1, x2) + tol and min(y1, y2) - tol <= y <= max(y1, y2) + tol:
                return True

    inside = False
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi + 1e-15) + xi):
            inside = not inside
        j = i
    return inside


def roof_height_at(x: float, y: float, room: dict, bbox: tuple[float, float, float, float]) -> float:
    xmin, xmax, ymin, ymax = bbox
    roof = room["roof"]
    rtype = roof["type"]
    if rtype == "flat":
        return float(roof["height_m"])
    he = float(roof["eaves_height_m"])
    hr = float(roof["ridge_height_m"])
    axis = roof.get("slope_axis", "y")
    if rtype == "shed":
        t = (y - ymin) / max(ymax - ymin, 1e-9) if axis == "y" else (x - xmin) / max(xmax - xmin, 1e-9)
        return he + max(0.0, min(1.0, t)) * (hr - he)
    # gable
    if axis == "y":
        mid = 0.5 * (ymin + ymax)
        half = max(0.5 * (ymax - ymin), 1e-9)
        dist = abs(y - mid) / half
    else:
        mid = 0.5 * (xmin + xmax)
        half = max(0.5 * (xmax - xmin), 1e-9)
        dist = abs(x - mid) / half
    return hr - max(0.0, min(1.0, dist)) * (hr - he)


def boxes_overlap_2d(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
    tol: float = 1e-6,
) -> bool:
    return (a[0] + tol < b[2] and b[0] + tol < a[2]) and (a[1] + tol < b[3] and b[1] + tol < a[3])


def boxes_overlap_3d(a, b, tol: float = 1e-6) -> bool:
    return (
        a[0] + tol < b[3] and b[0] + tol < a[3]
        and a[1] + tol < b[4] and b[1] + tol < a[4]
        and a[2] + tol < b[5] and b[2] + tol < a[5]
    )
