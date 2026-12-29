# 0.7.0's icon, run inside render3d.py after the other models, so its
# helpers are to hand.


@model("convert_mesh")
def _convert_mesh():
    # a post from a mesh, flat strips on the left of the picture, and on
    # the right what Convert Mesh makes of it: truly round
    tall, r = 1.6, 0.95

    def arc(first, last, n):
        # degrees from the side the picture is seen from, left being less
        turns = [math.radians(45 + first + (last - first) * i / n)
                 for i in range(n + 1)]
        return [(r * math.cos(t), r * math.sin(t)) for t in turns]

    strips = arc(-180, 0, 4)
    prism("Strips", strips, tall)
    prism("Round", arc(0, 180, 48), tall, mats_=("accent",))
    for x, y in strips[1:]:
        rod("Edge", (x, y, 0), (x, y, tall), 0.035)
    for a, b in zip(strips, strips[1:]):
        rod("Rim", a + (tall,), b + (tall,), 0.035)
