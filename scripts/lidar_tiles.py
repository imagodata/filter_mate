# the LiDAR HD tile (1 km) that covers most of each deciding zone
import json,urllib.request,urllib.parse,os,sys
z=json.load(open('zones/zones.json')); out={}
for n in sys.argv[1:]:
    b=z[n]['bbox']; best=None
    for X in (b[0]//1000,b[0]//1000+1):
        for Y in (b[1]//1000+1,b[1]//1000+2):   # named by its north-west corner
            w=min(b[2],X*1000+1000)-max(b[0],X*1000); h=min(b[3],Y*1000)-max(b[1],Y*1000-1000)
            if w>0 and h>0 and (best is None or w*h>best[0]): best=(w*h,X,Y)
    _,X,Y=best; cql=f"url_npl LIKE '%LHD_FXX_{X:04d}_{Y:04d}_%'"
    u='https://data.geopf.fr/wfs/ows?'+urllib.parse.urlencode(dict(SERVICE='WFS',VERSION='2.0.0',REQUEST='GetFeature',TYPENAMES='IGNF_LIDAR-HD_METADONNEE:metadata',COUNT=5,OUTPUTFORMAT='application/json',PROPERTYNAME='url_npl',CQL_FILTER=cql))
    f=json.load(urllib.request.urlopen(u,timeout=120))['features']; url=f[0]['properties']['url_npl'].replace('http://','https://') if f else None
    out[n]=dict(tile=[X*1000,Y*1000-1000,X*1000+1000,Y*1000],share=best[0]/1e6,url=url); print(n,out[n],flush=True)
json.dump(out,open('lidar/tiles.json','w'))
