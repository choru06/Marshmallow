"""SVG geometry shared by the Plasma surfaces and Aurorae window frames."""

# In a unit corner the inward diagonal crossing of x^4 + y^4 = 1 is
# (d, d). The two cubics meet there with the same tangent and curvature.
# At each straight edge the first three control points are collinear,
# so the curves enter and leave the straight edges with zero curvature.
DIAGONAL = 1 - 2 ** (-0.25)
# Minimax fit of the remaining control point against the radial error of
# the quartic. Maximum error is below 0.00085 of the radius.
TANGENT_CONTROL = 0.5624


def round_corner(radius, radius_y=None):
    """Relative SVG cubics from (0, ry) to (rx, 0) for a top-left corner.

    The optional second axis lets the shadow fall farther below a surface.
    Use one radius for the visible face and its mask.
    """
    rx = radius
    ry = radius if radius_y is None else radius_y
    if min(rx, ry) < 0:
        raise ValueError("Corner radii must be nonnegative")
    d = DIAGONAL
    a = TANGENT_CONTROL
    controls = ((0, a-1), (0, 2*d-1), (d, d-1),
                (d, -d), (a-d, -d), (1-d, -d))

    def coordinate(value):
        return f"{value:.5f}".rstrip("0").rstrip(".") or "0"

    points = [f"{coordinate(x*rx)},{coordinate(y*ry)}" for x, y in controls]
    return "c " + " ".join(points[:3]) + " c " + " ".join(points[3:])
