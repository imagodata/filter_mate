"""explore: the PDAL grids of a tile. usage: grids.py tile mode(raw|file) [window]"""
import json,subprocess,sys,time,os,resource
D=os.environ.get('LD','/s/lidar/chain'); n,mode=sys.argv[1:3]; win=float(sys.argv[3]) if len(sys.argv)>3 else 18
info=json.load(open(f'{D}/tiles.json'))[n] if os.path.exists(f'{D}/tiles.json') else None
x0,y0=(info['tile'][:2] if info else map(int,sys.argv[4:6])); tag=f'{n}_{mode}{"" if win==18 else int(win)}'+os.environ.get('SX','')
def w(name,kind,where=None,dt='float32'):
    s=dict(type='writers.gdal',filename=f'/s/chain/{tag}_{name}.tif',resolution=.5,binmode=True,output_type=kind,data_type=dt,nodata=-9999 if dt=='float32' else 0,origin_x=x0,origin_y=y0,width=2000,height=2000)
    if where: s['where']=where
    return s
SM=dict(slope=.1,scalar=.5,window=40); V=os.environ.get('V','')
st=[dict(type='readers.copc',filename=f'{D}/{n}.copc.laz'),dict(type='filters.expression',expression='ReturnNumber > 0' if mode=='raw' else 'ReturnNumber > 0 && Classification != 7 && Classification != 18 && Classification < 64')]
if mode=='raw':
    st+=[dict(type='filters.assign',value='Classification = 0')]
    if 'e' in V: st+=[dict(type='filters.elm')]
    if 'o' in V: st+=[dict(type='filters.outlier',method='statistical',mean_k=8,multiplier=3.0)]
    if 'r' in V: st+=[dict(type='filters.outlier',method='radius',radius=2.0,min_k=3)]
    if V: st+=[dict(type='filters.expression',expression='Classification != 7')]
    st+=[dict(type='filters.smrf',**SM)]
    tag=f'{n}_pure{V}'
st+=[w('ground','mean','Classification == 2 || Classification == 9' if mode=='file' else 'Classification == 2'),w('top','max'),w('n','count',None,'uint32'),w('multi','count','NumberOfReturns > 1','uint32'),w('first','count','ReturnNumber == 1','uint32')]
if mode=='file': st+=[w('b6','count','Classification == 6','uint32'),w('vegtop','max','Classification >= 3 && Classification <= 5')]
json.dump(dict(pipeline=st),open(f'/s/chain/{tag}.json','w')); t=time.time()
r=subprocess.run(['pdal','pipeline',f'/s/chain/{tag}.json'],capture_output=True,text=True); print(tag,r.returncode,r.stderr[-500:],round(time.time()-t,1),'s',resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss//1024,'MB')
