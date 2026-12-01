#!/bin/bash
# kullanim: bash /content/eval/run_eval.sh <m.onnx yolu> <etiket> [fast|full]
# fast: 100 cumle (sets/fast.csv), full: 500 cumle (sets/train_ref.csv). Cikti: results/<etiket>.json + tek satir + METRICS satiri
M=$1; L=$2; MODE=${3:-fast}
[ -z "$M" ] || [ -z "$L" ] && { echo "kullanim: run_eval.sh <m.onnx> <etiket> [fast|full]"; exit 1; }
E=/content/eval; PY=/content/evalenv/bin/python
[ "$MODE" = full ] && SET=$E/sets/train_ref.csv || SET=$E/sets/fast.csv
export CUDA_VISIBLE_DEVICES="" OMP_NUM_THREADS=16 MKL_NUM_THREADS=16
RUN="nice -n 19 taskset -c 32-47"
cd $E && mkdir -p out/$L/$MODE results
cp -n /content/sample/m.onnx.json $E/m.onnx.json 2>/dev/null
$RUN $PY synth_many.py --model $M --set $SET --out out/$L/$MODE 2>&1 | grep SYNTH
$RUN $PY score.py --label $L --wavdir out/$L/$MODE --set $SET 2>&1 | grep SCORE
if [ "$MODE" = fast ]; then CS=full; else CS=full; fi
$RUN $PY compare.py --label $L --set $( [ "$MODE" = full ] && echo train_ref || echo fast ) --champ ${CHAMP:-m2000} --champ_set train_ref 2>&1 | grep -v Warning
