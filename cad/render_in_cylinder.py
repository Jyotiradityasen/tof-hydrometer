import numpy as np, matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt, trimesh
from mpl_toolkits.mplot3d.art3d import Poly3DCollection
from matplotlib.patches import Polygon
import importlib.util
spec=importlib.util.spec_from_file_location('m','make_mount_v8.py'); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
parts,info=m.build(m.PARAMS); T=m.to_trimesh
R=trimesh.transformations.rotation_matrix(np.pi,[1,0,0])
def place(mesh,dz):
    t=mesh.copy(); t.apply_transform(R); t.apply_translation([0,0,dz]); return t
br=place(T(parts['bridge_v8_wide']),35.0)
ca=place(T(parts['carriage_v8_wide']),44.0)
OD,ID=72.5,64.9; Hc=330
glass=trimesh.creation.annulus(r_min=ID/2,r_max=OD/2,height=Hc,sections=96); glass.apply_translation([0,0,-Hc/2])
cap_top=-25; capm=trimesh.creation.cylinder(radius=5.5,height=20,sections=48); capm.apply_translation([12,0,cap_top-10])
stem=trimesh.creation.cylinder(radius=3.5,height=130,sections=32); stem.apply_translation([12,0,cap_top-20-65])
bulb=trimesh.creation.capsule(height=110,radius=14,count=[24,24]); bulb.apply_translation([12,0,cap_top-150-69])
liq=-125
print('z ranges', br.bounds[:,2], ca.bounds[:,2])
L=np.array([0.4,-0.6,0.7]); L/=np.linalg.norm(L)
def draw(ax,mesh,col,alpha=1):
    n=mesh.face_normals; sh=0.4+0.6*np.clip(n@L,0,1)
    fc=np.array(matplotlib.colors.to_rgb(col))[None]*sh[:,None]
    ax.add_collection3d(Poly3DCollection(mesh.triangles,facecolors=np.c_[fc,np.full(len(fc),alpha)],edgecolors='none'))
fig=plt.figure(figsize=(15,9))
ax=fig.add_subplot(121,projection='3d')
back=glass.slice_plane([0,0,0],[0,1,0]); draw(ax,back,'#cfe3ee',0.35)
liqm=trimesh.creation.cylinder(radius=ID/2-0.2,height=liq+Hc,sections=96); liqm.apply_translation([0,0,(liq-Hc)/2]); liqm=liqm.slice_plane([0,0,0],[0,1,0])
draw(ax,liqm,'#b08a5a',0.25)
for t,c in ((bulb,'#eeeeee'),(stem,'#eeeeee'),(capm,'#888888'),(ca,'#c8902a'),(br,'#3b78c2')): draw(ax,t,c)
ax.set_xlim(-90,90);ax.set_ylim(-90,90);ax.set_zlim(-240,60);ax.set_box_aspect((1,1,300/180));ax.set_axis_off();ax.view_init(14,-62)
ax.set_title('On the cylinder (front half of the glass cut away)',fontsize=12)
ax2=fig.add_subplot(122)
def sect(mesh,col,a=1,z=3):
    s=mesh.section([0,1,0],[0,0.01,0])
    if s is None: return
    p,_=s.to_planar(to_2D=np.array([[1,0,0,0],[0,0,1,0],[0,1,0,0],[0,0,0,1]]),check=False)
    for poly in p.polygons_full:
        ax2.add_patch(Polygon(np.array(poly.exterior.coords),closed=True,fc=col,ec='k',lw=0.4,alpha=a,zorder=z))
ax2.add_patch(plt.Rectangle((-ID/2,-240),ID,liq+240,fc='#b08a5a',alpha=0.25,zorder=0))
sect(glass,'#cfe3ee',1,1)
for t,c in ((bulb,'#eeeeee'),(stem,'#eeeeee'),(capm,'#888888'),(ca,'#c8902a'),(br,'#3b78c2')): sect(t,c)
ax2.axhline(0,color='r',lw=0.8,ls='--'); ax2.text(44,1.5,'rim (0)',color='r',fontsize=9)
def lab(z,t,x=46): ax2.annotate(t,(36.5,z),(x,z),fontsize=9,va='center',arrowprops=dict(arrowstyle='-',lw=0.5))
lab(35,'sensor face +35 mm'); lab(cap_top,'cap top (example)'); lab(-75,'cage bottom -75')
lab(liq,'soil-water level (example)')
ax2.set_xlim(-60,110); ax2.set_ylim(-240,60); ax2.set_aspect('equal'); ax2.set_xticks([]); ax2.set_ylabel('mm from the rim')
ax2.set_title('Side cut-through',fontsize=12)
for s in ('top','right','bottom'): ax2.spines[s].set_visible(False)
plt.tight_layout(); plt.savefig('v8_in_cylinder.png',dpi=110)
