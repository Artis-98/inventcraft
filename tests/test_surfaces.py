"""The surface tools underneath: stitching, patches, ruled, trim, extend,
thicken, sculpt and repair, each against an area or volume worked out by
hand."""
import math
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from inventcraft.core import kernel as k, surfaces as s               # noqa: E402

FAILS = []


def check(name, ok, said=""):
    print("  %s  %s%s" % ("PASS" if ok else "FAIL", name,
                          "" if ok else "   %s" % (said,)), flush=True)
    if not ok:
        FAILS.append(name)


def t(name, work, want=None, tol=1e-3):
    try:
        got = work()
    except Exception as exc:                            # noqa: BLE001
        check(name, False, repr(exc))
        return
    number = isinstance(want, (int, float)) and not isinstance(want, bool)
    check(name, want is None or (abs(got - want) <= tol * max(1, abs(want))
                                 if number else got == want),
          "%s, want %s" % (got, want))


# flake8: noqa: E501,E702
box=k.box(40,30,20); F=k.faces(box)
def face(n): return next(f for f in F if (q:=k.face_normal(f)) and sum(a*b for a,b in zip(q,n))>.99)
top=face((0,0,1)); five=s.without_faces(box,[top])
rim=s.free_edges(five)
t("open box area",lambda:s.area(five),2*40*20+2*30*20+1200); t("is surface",lambda:s.is_surface(five),True); t("rim",lambda:len(rim),4)
lid=s.patch(rim); t("flat patch",lambda:s.area(lid),1200)
t("stitch to a solid",lambda:k.volume(s.stitch([five,lid])),24000); t("solid sound",lambda:k.sound(s.stitch([five,lid])),True)
t("stitch kept surface",lambda:s.is_surface(s.stitch([five,lid],solid=False)),True)
t("stitch open stays",lambda:s.is_surface(s.stitch([five])),True)
cyl=k.cylinder(10,30); side=next(f for f in k.faces(cyl) if k.face_normal(f) is None or abs(k.face_area(f)-2*math.pi*300)<1); tube=s.quilt([side])
t("tube free edges",lambda:len(s.free_edges(tube)),2)
te=s.free_edges(tube); hi=max(te,key=lambda e:k.shape_centre(e)[2])
t("patch tangent dome",lambda:s.area(s.patch([hi],[side],"tangent"))>math.pi*100*1.2,True)
t("patch smooth",lambda:s.area(s.patch([hi],[side],"smooth"))>math.pi*100,True)
t("extend tube",lambda:s.area(s.extend(tube,[hi],10)),2*math.pi*10*40); t("extend tube faces",lambda:len(k.faces(s.extend(tube,[hi],10))),1)
t("thicken tube out",lambda:k.volume(s.thicken(tube,2)),math.pi*(144-100)*30); t("thicken tube in",lambda:k.volume(s.thicken(tube,2,"in")),math.pi*(100-64)*30); t("thicken both",lambda:k.volume(s.thicken(tube,2,"both")),math.pi*(121-81)*30)
t("thicken open box out",lambda:k.volume(s.thicken(five,2)),44*34*22-24000); t("thicken open box in",lambda:k.volume(s.thicken(five,2,"in")),24000-36*26*18); t("sound",lambda:k.sound(s.thicken(five,2)),True)
t("offset tube",lambda:s.area(s.offset(tube,5)),2*math.pi*15*30); t("offset box",lambda:s.area(s.offset(five,5)),2*50*25+2*40*25+2000); t("offset 0",lambda:s.area(s.offset(five,0)),s.area(five))
flat=s.quilt([top]); fe=s.free_edges(flat)
t("extend flat 1 edge",lambda:s.area(s.extend(flat,[fe[0]],10)) ,1200+10*k.edge_length(fe[0])); t("one face",lambda:len(k.faces(s.extend(flat,[fe[0]],10))),1)
t("extend flat all",lambda:s.area(s.extend(flat,fe,10)),60*50)
t("ruled normal",lambda:s.area(s.ruled(flat,fe,10)),140*10); t("ruled tangent",lambda:s.area(s.ruled(flat,fe,10,"tangent")),60*50-1200); t("ruled angle",lambda:s.area(s.ruled(flat,fe[:1],10,"normal",30)),10*k.edge_length(fe[0])); t("ruled vector",lambda:s.area(s.ruled(flat,fe[:1],10,"vector",0,(0,0,1))),10*k.edge_length(fe[0]))
t("ruled round tangent",lambda:s.area(s.ruled(cyl,[e for e in k.edges(cyl) if abs(k.shape_centre(e)[2]-30)<1e-6][:1],5,"tangent",faces=[max(k.faces(cyl),key=lambda f:k.shape_centre(f)[2])])),math.pi*(225-100),2e-3)
mid=s.big_plane((20,0,0),(1,0,0),flat); t("trim",lambda:(round(s.area(s.trim(flat,mid)),6),k.bounding_box(s.trim(flat,mid))[3]>20.1),(600.0,False)); t("trim flip",lambda:k.bounding_box(s.trim(flat,mid,True))[3]>20.1,True)
t("trim at",lambda:k.bounding_box(s.trim(flat,mid,at=[(5,5,20)]))[0]>19.9,True)
t("extend to",lambda:s.area(s.extend_to(flat,[max(fe,key=lambda e:k.shape_centre(e)[0])],s.big_plane((55,0,0),(1,0,0),k.box(60,30,30)))),55*30)
planes=[s.big_plane(o,n,k.box(20,20,20)) for o,n in (((0,0,0),(1,0,0)),((20,0,0),(1,0,0)),((0,0,0),(0,1,0)),((0,20,0),(0,1,0)),((0,0,0),(0,0,1)),((0,0,20),(0,0,1)))]
t("sculpt new",lambda:k.volume(s.sculpt(planes)),8000)
roof=k.cylinder(25,30,(20,0,5),(0,1,0))
seg=lambda R,h:R*R*math.acos((R-h)/R)-(R-h)*math.sqrt(2*R*h-h*h)
cut=s.big_plane((0,0,12),(0,0,1),box); t("sculpt cut",lambda:k.volume(s.sculpt([cut],box,"cut")),40*30*12); t("sculpt cut flip",lambda:k.volume(s.sculpt([cut],box,"cut",True)),40*30*8)
t("sculpt join a roof",lambda:k.volume(s.sculpt([s.quilt([roof])],k.box(80,30,20,),"join")),None)
tilt=s.big_plane((20,15,25),(0.2,0,1),k.box(80,80,80)); t("replace face up",lambda:k.volume(s.replace_faces(box,[top],tilt)),40*30*25); tl=s.big_plane((20,15,15),(0.2,0,1),k.box(80,80,80)); t("replace face down",lambda:k.volume(s.replace_faces(box,[top],tl)),40*30*15)
t("repair",lambda:(round(k.volume(s.repair(box)),6),s.faults(box)),(24000.0,[])); t("repair broken",lambda:round(k.volume(s.repair(k.compound([s.solid_of(s.quilt([five,lid]))]))),3),24000)



# A top replacement below the centre still leaves the bottom in place.

block = k.box(110, 66, 44, (-55, -33, 0))
uprights = [e for e in k.edges(block) if k.bounding_box(e)[5] -
            k.bounding_box(e)[2] > 43]
curve = k._spline_curve([(x, -60, z) for x, z in
                         [(-90, 20), (-45, 8), (0, 20), (45, 32), (90, 20)]],
                        (0, 1, 0), True, False)
skin = k.extrude(BRepBuilderAPI_MakeEdge(curve).Edge(), (0, 1, 0), 120)
for label, solid in (("plain", block), ("rounded", k.fillet(block, uprights, 10))):
    lid = max(k.faces(solid), key=lambda f: k.shape_centre(f)[2])
    result = s.replace_faces(solid, [lid], skin)
    check(label + " keeps bottom under wavy replacement",
          k.point_inside(result, (0, 0, 2)) and
          not k.point_inside(result, (0, 0, 42)), k.bounding_box(result))
    floor = min(k.faces(solid), key=lambda f: k.shape_centre(f)[2])
    upper = s.replace_faces(solid, [floor], skin.Reversed())
    check(label + " keeps top when replacing bottom",
          k.point_inside(upper, (0, 0, 42)) and
          not k.point_inside(upper, (0, 0, 2)), k.bounding_box(upper))

print("a ruled surface that would close to a point")
rim_of_hole = [e for e in k.edges(cyl)
               if abs(k.shape_centre(e)[2] - 30) < 1e-6][:1]
try:
    s.ruled(cyl, rim_of_hole, 10, "tangent", flip=True,
            faces=[max(k.faces(cyl), key=lambda f: k.shape_centre(f)[2])])
    said = ""
except k.KernelError as exc:
    said = str(exc)
check("is refused with a reason", "to a point" in said, said)

print("a patch in line with what is beside it")


def opening(shape, z, condition):
    top = [f for f in k.faces(shape) if k.bounding_box(f)[2] > z - 0.01]
    left = s.without_faces(shape, top)
    rim = s.free_edges(left)
    lid = s.patch(rim, [s.faces_of_edge(left, e)[0] for e in rim], condition)
    return k.volume(s.stitch([left, lid], 0.05))


cap = math.pi * 100 * 30 + 2 / 3 * math.pi * 1000
t("a tube's lid is near a half ball", lambda: opening(k.cylinder(10, 30), 30, "tangent"), cap, 0.02)
said = ""
try:
    opening(box, 20, "tangent")
except k.KernelError as exc:
    said = str(exc)
check("sharp corners are explained", "sharp corner" in said, said)
tall = [e for e in k.edges(box) if k.bounding_box(e)[5] - k.bounding_box(e)[2] > 19]
smooth = k.fillet(box, tall, 6)
t("rounded ones are followed", lambda: opening(smooth, 20, "tangent") > k.volume(smooth) * 1.2, True)
ball = k.boolean(k.sphere(20), k.cylinder(6, 30, (0, 0, 5)), "cut")
skin = max(k.faces(ball), key=s.area)
hole = [e for e in s.free_edges(skin) if abs(k.edge_length(e) - 12 * math.pi) < 0.1]
for condition in ("tangent", "smooth"):
    t("a hole in a ball, %s" % condition, lambda: s.area(s.patch(hole, [skin], condition)),
      40 * math.pi * (20 - math.sqrt(364)), 0.01)

print("a tube wall under an open curved roof")
wall = max(k.faces(k.cylinder(8, 60, (40, 15, 0))), key=s.area)
arch = max(k.faces(k.cylinder(25, 90, (40, -30, 10), (0, 1, 0))), key=s.area)
steps = 4000
column = sum(2 * math.sqrt(64 - x * x) * (math.sqrt(625 - x * x) - 10) * 16 / steps
             for x in (-8 + 16 * (i + 0.5) / steps for i in range(steps)))
base = k.box(80, 30, 20)
t("only the column is added", lambda: k.volume(s.sculpt([s.quilt([wall]), s.quilt([arch])], base, "join")) - 48000, column, 1e-3)

print("%d FAILED: %s" % (len(FAILS), FAILS) if FAILS else "all passed")
sys.exit(1 if FAILS else 0)
