# run-tests.ps1 - run the CadForge test parts and print one line per part.
#   powershell -ExecutionPolicy Bypass -File $env:USERPROFILE\CadForge\run-tests.ps1 [-Only name,name]
param([string[]]$Only)
$Root = "$env:USERPROFILE\CadForge"
$tests = [ordered]@{
  'L-bracket'  = 'L bracket from 2 mm steel: legs 50 mm and 40 mm (outside), 30 mm wide, inner bend radius 2 mm, four 6 mm holes in the 50 mm leg on a 20 x 15 mm pattern'
  'U-channel'  = 'U channel from 2 mm aluminium: 50 mm base, 30 mm sides, 150 mm long, three 6 mm holes in the base 50 mm apart along the length'
  'Z-bracket'  = 'Z bracket 3 mm steel: 25 mm bottom flange, 60 mm web, 25 mm top flange, 40 mm wide, one 9 mm hole in the middle of each flange'
  'flange'     = 'Round flange plate 150 mm diameter, 12 mm thick, 60 mm centre bore, 8 holes of 11 mm on a 120 mm pitch circle, 1 mm chamfer on the outer top edge'
  'base-plate' = 'Rectangular base plate 120 x 80 mm, 6 mm thick, 4 corner holes of 9 mm, 10 mm from each edge, 5 mm radius on the vertical corners'
  'mount-plate'= 'Mounting plate 200 x 100 x 8 mm with a 50 mm centre hole and six 8.5 mm holes: three along each long side, 15 mm from that edge, 80 mm apart'
  'cover-plate'= 'Cover plate 300 x 150 x 3 mm, 10 mm corner radius, ten 6.5 mm holes: four along each long side 90 mm apart and one in the middle of each short side, all 10 mm from the edge'
  'lamp-shade' = 'Spun aluminium lamp shade: 1.2 mm wall, inner diameter 220 mm at the rim, 90 mm deep, flat bottom 80 mm diameter with a 15 mm corner radius, 10 mm flat flange around the rim, and a 28 mm hole in the centre of the bottom for the lamp holder'
  'shaft'      = 'Stepped shaft: 30 mm diameter for 40 mm, then 20 mm diameter for 60 mm, 1 mm chamfer on both ends, 8 mm hole through the centre'
  'pocket-block'= 'Block 80 x 50 x 30 mm with a pocket 60 x 30 mm, 15 mm deep in the top face, and four 6.6 mm through holes 8 mm from the edges'
  'enclosure'  = '3D printed box 100 x 70 x 40 mm outside, open at the top, 2.5 mm walls and bottom, 5 mm radius on the vertical corners'
  'bearing-block' = 'Bearing block 90 x 60 x 40 mm: 25 mm bore through from the top, 42 mm bearing seat 12 mm deep from the top, four 6.6 mm through holes on a 70 x 40 mm pattern'
  'cone-hopper'= 'Spun steel cone hopper: 1 mm wall, 300 mm inner diameter at the top, 40 mm outlet hole at the bottom, 250 mm deep, 20 mm flange at the top with 8 holes of 7 mm evenly spaced'
}
$stamp = Get-Date -Format "yyyyMMdd-HHmm"
foreach ($k in $tests.Keys) {
  if ($Only -and ($Only -notcontains $k)) { continue }
  $out = "$Root\jobs\test-$stamp-$k"
  & "$Root\venv\Scripts\python.exe" "$Root\app\cadforge.py" $tests[$k] --out $out *> $null
  $r = Get-Content "$out\report.json" -Raw | ConvertFrom-Json
  $att = (Get-ChildItem "$out\attempts" -Directory -ErrorAction SilentlyContinue).Count
  "{0,-12} {1,-8} {2,4} s  attempts {3}  {4}" -f $k, $r.status, $r.seconds, $att, (($r.open_problems + $r.reviewer_notes) -join ' | ')
}
