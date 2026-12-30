cd /tmp/qaw
. /home/claude/work/env.sh; export OMP_NUM_THREADS=1
timeout 900 python /home/claude/work/qa-window/benchmarks/integration32/closing.py "paste, even faces" > closing4.log 2>&1
for t in test_social_window32 test_compare32 test_photo_groups32 test_group_view32 test_shortcuts25 test_seams32 test_library_seams32 test_eye_view31 test_context_menu32 test_narrow_rows32 test_languages28 test_card_import_dialog32; do echo "== $t"; TMO=900 N=4 bash t.sh $t; done
echo END
