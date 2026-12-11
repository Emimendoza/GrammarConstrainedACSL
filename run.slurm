#!/home/emendoz/startprefix
#SBATCH --job-name=test
#SBATCH --output=/home/emendoz/out/test_%A_%a.out
#SBATCH --error=/home/emendoz/out/test_%A_%a.err
#SBATCH --time=24:00:00
#SBATCH --cpus-per-task=2
#SBATCH --ntasks=1
#SBATCH --mem=60G
#SBATCH --gpus-per-task=1
#SBATCH --constraint gpu_type_h200|gpu_type_h100|gpu_type_a100_80gb
#SBATCH --array=0-6
#SBATCH --mail-user=emendoz@clemson.edu
#SBATCH --mail-type=END,FAIL
#SBATCH --requeue

QUANTS=("Q1_0" "Q2_K" "Q3_K_M" "Q4_K_M" "Q5_K_M" "Q6_K" "Q8_0")

export LLAMA_ARG_THREADS=2
export MAX_TOKENS=8192
export TOKEN_MULTIPLIER=2
export GRAMMAR_FILE=tools/gbnf/acsl.gbnf

make out/${QUANTS[$SLURM_ARRAY_TASK_ID]}.json
