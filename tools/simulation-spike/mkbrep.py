import sys; sys.path.insert(0,"wt2")
from OCP.BRepPrimAPI import *; from OCP.BRepAlgoAPI import *; from OCP.gp import *; from OCP.BRepTools import BRepTools; from inventcraft.core import kernel
b=BRepPrimAPI_MakeBox(100,10,10).Shape(); BRepTools.Write_s(b,"beam.brep"); print([tuple(round(c) for c in kernel.shape_centre(f)) for f in kernel.faces(b)])
p=BRepPrimAPI_MakeBox(gp_Pnt(-100,-20,0),gp_Pnt(100,20,5)).Shape(); h=BRepAlgoAPI_Cut(p,BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0,0,-1),gp_Dir(0,0,1)),5,10).Shape()).Shape(); BRepTools.Write_s(h,"hole.brep"); print([tuple(round(c) for c in kernel.shape_centre(f)) for f in kernel.faces(h)])
