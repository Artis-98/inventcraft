import sys,time; pass
import numpy as np, scipy.sparse as sp, scipy.sparse.linalg as sl, pyamg
from netgen.occ import OCCGeometry
import netgen.meshing as nm
def mesh(path,h,curv=2):
    from netgen import occ
    s=OCCGeometry(path)
    m=s.GenerateMesh(maxh=h,curvaturesafety=curv,grading=.3); m.SecondOrder(); 
    X=np.array([p.p for p in m.Points()]); T=np.array([[v.nr-1 for v in e.points] for e in m.Elements3D()]); 
    S=[(m.FaceDescriptor(e.index).surfnr if False else e.index,[v.nr-1 for v in e.points]) for e in m.Elements2D()]
    return X,T,S
def dN(L):  # netgen TET10: 4 corners then edges (01,02,03,12,13,23)
    g=np.array([[-1,-1,-1],[1,0,0],[0,1,0],[0,0,1.]]); out=[(4*L[i]-1)*g[i] for i in range(4)]
    for i,j in ((0,1),(0,2),(0,3),(1,2),(1,3),(2,3)): out.append(4*(L[i]*g[j]+L[j]*g[i]))
    return np.array(out)
a,b=.58541020,.13819660
GP=[np.array([a if i==k else b for i in range(4)]) for k in range(4)]
def D(E,n): 
    l=E*n/((1+n)*(1-2*n)); m=E/(2*(1+n)); d=np.zeros((6,6)); d[:3,:3]=l; d[range(3),range(3)]+=2*m; d[range(3,6),range(3,6)]=m; return d
def Bm(X,T,L):
    g=dN(L); J=np.einsum('eni,nj->eij',X[T],g); det=np.linalg.det(J); G=np.einsum('nj,eji->eni',g,np.linalg.inv(J)); B=np.zeros((len(T),6,30))
    for k in range(10):
        x,y,z=G[:,k,0],G[:,k,1],G[:,k,2]; c=3*k
        B[:,0,c]=x;B[:,1,c+1]=y;B[:,2,c+2]=z;B[:,3,c]=y;B[:,3,c+1]=x;B[:,4,c+1]=z;B[:,4,c+2]=y;B[:,5,c]=z;B[:,5,c+2]=x
    return B,det
def solve(X,T,S,E,nu,fix,load,F):
    t=time.time(); C=D(E,nu); K=0
    for L in GP:
        B,det=Bm(X,T,L); 
        if (det<=0).all(): det=-det
        assert (det>0).all(),("inverted",(det<=0).sum()); K=K+np.einsum('eki,kl,elj,e->eij',B,C,B,det/24,optimize=True)
    dof=(3*T[:,:,None]+np.arange(3)).reshape(len(T),30); n=3*len(X)
    A=sp.csr_matrix((K.ravel(),(np.repeat(dof,30,1).ravel(),np.tile(dof,(1,30)).ravel())),shape=(n,n))
    f=np.zeros(n); area=0
    q3=[(1/6,1/6),(2/3,1/6),(1/6,2/3)]
    for i,v in S:
        if i!=load: continue
        P=X[v]   # netgen TRIG6: corners, then edges opposite corner 0,1,2
        for u,w in q3:
            l=[1-u-w,u,w]; N=[l[k]*(2*l[k]-1) for k in range(3)]+[4*l[1]*l[2],4*l[0]*l[2],4*l[0]*l[1]]
            gl=np.array([[-1,-1],[1,0],[0,1.]]); g=np.array([(4*l[k]-1)*gl[k] for k in range(3)]+[4*(l[p]*gl[q]+l[q]*gl[p]) for p,q in ((1,2),(0,2),(0,1))])
            j=P.T@g; da=np.linalg.norm(np.cross(j[:,0],j[:,1]))/6; area+=da
            for k in range(6): f[3*v[k]:3*v[k]+3]+=np.array(F)*N[k]*da
    f/=area; held=np.unique([k for i,v in S if i==fix for k in v]); free=np.ones(n,bool); free[(3*held[:,None]+range(3)).ravel()]=False; idx=np.where(free)[0]
    Af=A[idx][:,idx]; t1=time.time()
    R=np.zeros((n,6)); R[0::3,0]=1;R[1::3,1]=1;R[2::3,2]=1;R[0::3,3]=-X[:,1];R[1::3,3]=X[:,0];R[1::3,4]=-X[:,2];R[2::3,4]=X[:,1];R[0::3,5]=X[:,2];R[2::3,5]=-X[:,0]
    ml=pyamg.smoothed_aggregation_solver(Af.tobsr((3,3)) if len(idx)%3==0 else Af,B=R[idx],strength=('symmetric',{'theta':.0}),max_coarse=300); res=[]
    u=np.zeros(n); u[idx]=ml.solve(f[idx],tol=1e-8,accel='cg',residuals=res); t2=time.time()
    st=np.zeros((len(X),6)); cnt=np.zeros(len(X)); q=np.zeros((len(T),4,6))
    for k,L in enumerate(GP): B,_=Bm(X,T,L); q[:,k]=np.einsum('eki,ei->ek',B,u[dof])@C
    M=np.linalg.inv(np.array([[g[i] for i in range(4)] for g in GP])); c=np.einsum('ik,ekj->eij',M,q)
    allp=np.concatenate([c]+[((c[:,i]+c[:,j])/2)[:,None] for i,j in ((0,1),(0,2),(0,3),(1,2),(1,3),(2,3))],1)
    for k in range(10): np.add.at(st,T[:,k],allp[:,k]); np.add.at(cnt,T[:,k],1)
    st/=cnt[:,None]; s=st.T; vm=np.sqrt(.5*((s[0]-s[1])**2+(s[1]-s[2])**2+(s[2]-s[0])**2)+3*(s[3]**2+s[4]**2+s[5]**2))
    print(f"nodes {len(X)} assemble {t1-t:.1f}s solve {t2-t1:.1f}s its {len(res)}"); return u.reshape(-1,3),st,vm,area
if __name__=="__main__":
    for h in (5,2.5):
        t=time.time(); X,T,S=mesh("beam.brep",h); print("mesh %.1fs"%(time.time()-t),T.shape)
        u,st,vm,A=solve(X,T,S,210000,.3,1,2,(0,0,-100)); print("tip",-u[:,2].min(),"want 0.1905+shear 0.0015; area",A,"mid stress",np.abs(st[np.abs(X[:,0]-50)<.6,0]).max() if (np.abs(X[:,0]-50)<.6).any() else "","want 30")
    for h in (10,4):
        t=time.time(); X,T,S=mesh("hole.brep",h,4); print("mesh %.1fs"%(time.time()-t),T.shape)
        ends=sorted((X[v][:,0].mean(),i) for i,v in S); u,st,vm,A=solve(X,T,S,210000,.3,ends[0][1],ends[-1][1],(20000,0,0)); r=(np.hypot(X[:,0],X[:,1])<5.01); print("peak at hole",st[r,0].max(),"want about 100*3*0.. = Kt 2.42 on net 133 =", 2.42*20000/(30*5))
