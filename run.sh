#!/bin/bash
source .venv/bin/activate

echo "Starting Smart Attendance System with Auto-Restart..."

while true; do
    echo "[$(date)] Launching App..."
    export OMP_NUM_THREADS=1
    export MKL_NUM_THREADS=1
    export OPENBLAS_NUM_THREADS=1
    export VECLIB_MAXIMUM_THREADS=1
    .venv/bin/python3 app.py
    
    EXIT_CODE=$?
    if [ $EXIT_CODE -eq 0 ]; then
        echo "[$(date)] App stopped normally. Exiting loop."
        break
    else
        echo "[$(date)] App crashed or was killed (Exit Code: $EXIT_CODE). Restarting in 5 seconds..."
        sleep 5
    fi
done
#cd /Users/shauryatiwari/attendance && ./run.sh 