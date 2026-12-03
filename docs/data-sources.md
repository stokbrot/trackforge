# Where to get geodata

You need **terrain heights (DEM / DGM)** and **aerial photos (orthophotos)** for the road + ~400 m around it.
Nice to have: **3D buildings (LoD2, CityGML)**, **laser points (LAS/LAZ)**, **canopy height (nDSM)**.
Put the files (zips are fine) into `<project>/data/dem`, `data/aerial`, `data/buildings`, `data/laser`, `data/canopy`.

Portals change - this table is a starting point. The `geodata-scout` agent checks the current state for your
exact place and writes step-by-step instructions. Always copy the licence/attribution into `data.credit`.

## Germany (open data in almost every state; licence mostly dl-de/by-2-0 or dl-de/zero-2-0)
| State | Portal (start here) | Typical products |
|---|---|---|
| Baden-Württemberg | opengeodata.lgl-bw.de | DGM1, DOP20, LoD2 |
| Bayern | geodaten.bayern.de/opengeodata | DGM1, DOP20/40, LoD2, laser (LAZ) |
| Berlin | gdi.berlin.de (Geoportal Berlin) | DGM1, DOP, LoD2 |
| Brandenburg | data.geobasis-bb.de | DGM1, DOP20, LoD2 |
| Bremen / Hamburg | geoportal.bremen.de · transparenz.hamburg.de | DGM1, DOP, LoD2 |
| Hessen | gds.hessen.de | DGM1, DOP20, LoD2 |
| Mecklenburg-Vorpommern | geoportal-mv.de (GAIA-MV) | DGM1, DOP, LoD2 |
| Niedersachsen | opengeodata.lgln.niedersachsen.de | DGM1, DOP20, LoD2 |
| Nordrhein-Westfalen | opengeodata.nrw.de/produkte | DGM1, DOP10, LoD2, laser |
| Rheinland-Pfalz | lvermgeo.rlp.de / geoportal.rlp.de | DGM1, DOP20, LoD2 |
| Saarland | geoportal.saarland.de | DGM, DOP |
| Sachsen | landesvermessung.sachsen.de → Download offene Geodaten (geodaten.sachsen.de) | DGM1 (XYZ/GeoTIFF), DOM1, DOP20, LoD2, laser (LAZ) |
| Sachsen-Anhalt | geodatenportal.sachsen-anhalt.de | DGM1, DOM1, DOP20, LoD2, laser |
| Schleswig-Holstein | geodaten.schleswig-holstein.de | DGM1, DOP, LoD2 |
| Thüringen | geoportal.thueringen.de → Download offene Geodaten | DGM1, DOP20, LoD2, laser |
CRS: ETRS89 / UTM 32N (EPSG:25832) in the west, UTM 33N (EPSG:25833) in the east (Sachsen, Brandenburg, Berlin, MV, Thüringen partly).

## Other countries
| Country | Terrain | Aerial | Buildings | Notes |
|---|---|---|---|---|
| Switzerland | swisstopo swissALTI3D (0.5 m) | swisstopo SWISSIMAGE 10 cm | swissBUILDINGS3D | free since 2021, EPSG:2056 – swisstopo.admin.ch → Geodata |
| Austria | ALS-DGM 1 m per state (data.gv.at, search "DGM" + state) | basemap.at orthophoto / state portals | some states LoD2 | licences mostly CC BY 4.0 |
| Netherlands | AHN (DTM 0.5 m) via PDOK / ahn.nl | PDOK Luchtfoto (open, 25 cm / 8 cm) | 3D BAG (3dbag.nl, LoD2.2) | EPSG:28992 |
| France | IGN RGE ALTI 1 m, LiDAR HD | IGN BD ORTHO 20 cm | IGN BD TOPO (footprints + heights) | geoservices.ign.fr, Licence Ouverte, EPSG:2154 |
| United Kingdom | Environment Agency LiDAR DTM 1 m (England), Scotland/Wales portals | no free national high-res orthophoto | OS OpenMap (footprints) | environment.data.gov.uk/survey, OGL |
| USA | USGS 3DEP 1 m / 1/3" via The National Map Downloader | NAIP (~60 cm, public domain) | Microsoft/Overture footprints | apps.nationalmap.gov/downloader |
| Japan | GSI 基盤地図情報 DEM 5 m / 10 m (fgd.gsi.go.jp) | GSI seamless photo tiles (credit GSI) | PLATEAU (3D city models, some cities) | check terms per product |
| Anywhere | Copernicus DEM GLO-30 (30 m), OpenTopography | – (Sentinel-2 10 m only as far ground) | OpenStreetMap (`data.osm: true`) | 30 m terrain is rough: expect a smoothed road |

**Never** use Google/Bing/Apple imagery or Street View images *inside* the track - their terms forbid it.
Looking at them for reference while you trace or detail is fine.

## Street-level imagery (detail pass, `tf walk`) - Street View is the default, the rest is optional

| Source | Licence | Needs | Notes |
|---|---|---|---|
| own photos (`data/photos/`) | yours | phone with location on | newest and best; 360° photos work too |
| Mapillary | CC BY-SA 4.0 | free token (mapillary.com/dashboard/developers) | worldwide; SfM-corrected positions; detected signs, lamps, poles → `build/walk/features.json` |
| Panoramax | per image (mostly CC BY-SA / etalab-2.0) | nothing | mainly France, growing in Europe |
| Google Street View | – | – | Claude **looks** at it in the browser via the link `tf walk` writes per station (nothing is saved or downloaded) |

## Formats trackforge reads
Rasters: everything GDAL reads (GeoTIFF, JPG/PNG + world file, JP2, ASC, XYZ text grids, ...).
Buildings: CityGML (LoD1/LoD2), GeoJSON, Shapefile, GeoPackage, FlatGeobuf. Laser: LAS/LAZ (ground class 2).
Different coordinate systems are reprojected automatically; set `data.crs` only if a file has none.
