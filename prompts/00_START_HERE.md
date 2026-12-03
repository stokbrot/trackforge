# Prompts

Start Claude Code in the repository folder (`claude`). The skills do most of the work - you can simply type
`/new-track`. If you prefer one big prompt, copy this and fill in the <...>:

```
Build me an Assetto Corsa track of a real road with trackforge.
Road: <Google Maps link(s) or start/end coordinates, street names>
Type: <circuit | point to point>, layouts: <e.g. full loop + short sprint from X to Y>
Country/region: <...>   Project folder: <C:/Users/me/tracks/my_road>   AC folder: <.../steamapps/common/assettocorsa>
What matters to me: <e.g. the village must look like the real one; I live there; forests on the hill>
My name for the credits: <...>
Work through the skills: new-track, geodata, trace-road, build-track, detail-pass, export-test.
Tell me exactly what I must do myself (download data, draw the road, test in game), in <language>.
Look at every QA picture before you say something is done. Never delete my files.
```

Other ready prompts: `01_detail.md` (more realism), `02_feedback.md` (after driving), `03_new_country_kit.md`.
