#! /usr/bin/env python3
from acsl_study import load_validated_dataset, run_solvers, ValidatedExample
import requests
import json
import subprocess
import os
import sys
import time
import signal
from pathlib import Path
from random import randint

import secrets
import string
PROMPT=R'''You are a helpful assistant that creates ACSL (ANSI/ISO C Specification Language) function contracts for C functions. Given a C function implementation, you will generate the corresponding ACSL contract that specifies the function's behavior, including preconditions, postconditions, and any relevant invariants. Reply only with the ACSL contract (starting at /*@ and ending at */) without any additional text or explanation.'''

def handle_sigterm(signum, frame):
    print("SIGTERM received. Finishing current task...")
    sys.exit(0)

signal.signal(signal.SIGTERM, handle_sigterm)
signal.signal(signal.SIGINT, handle_sigterm)

def generate_secure_string(length=32):
    alphabet = string.ascii_letters + string.digits
    return ''.join(secrets.choice(alphabet) for _ in range(length))

def wait_for_200_response(url, timeout=600):
    start_time = time.time()
    while time.time() - start_time < timeout:
        try:
            response = requests.get(url)
            if response.status_code == 200:
                return True
        except requests.exceptions.RequestException:
            pass
        time.sleep(1)
    raise TimeoutError(f'Server did not respond with 200 OK within {timeout} seconds.')

def start_server(model_path: str):
    port = randint(8000, 65535)
    api_token = generate_secure_string()
    os.environ['LLAMA_API_KEY'] = api_token
    cmd = ['llama', 'serve', '--model', model_path, '--port', str(port), '-c', '32000', '-np', '1', '--reasoning', 'off', '-ngl','999999999']
    proc = subprocess.Popen(cmd)
    wait_for_200_response(f'http://localhost:{port}/v1/health')
    return {
        'basename': f'http://localhost:{port}',
        'api_key': api_token,
        'process': proc
    }


def get_env(var_name: str) -> str:
    value = os.getenv(var_name)
    if value is None:
        raise ValueError(f'Environment variable "{var_name}" is not set.')
    return value

GRAMMAR_FILE = os.getenv('GRAMMAR_FILE')
TOKEN_MULTIPLIER = float(get_env('TOKEN_MULTIPLIER'))
MAX_TOKENS = int(get_env('MAX_TOKENS'))
if GRAMMAR_FILE is not None:
    with open(GRAMMAR_FILE, 'r') as f:
        GRAMMAR = f.read()
else:
    GRAMMAR = None

def build_impl(example: ValidatedExample, contract: str | None = None) -> str:
    includes = f'{example.includes}\\n' if example.includes else ''
    _contract = f'{contract}\\n' if contract else ''
    return f'{includes}{_contract}{example.implementation}'

def generate_acsl(
        example: ValidatedExample,
        basename: str,
        api_key: str,
        grammar: str | None = None,
        seed=42
):
    impl = build_impl(example)
    headers = {'Authorization': f'Bearer {api_key}'}
    tokenize_response = requests.post(f'{basename}/tokenize', headers=headers, json={
        'content': example.contract,
        'add_special': True
    }).json()
    max_tokens = int(max(MAX_TOKENS, len(tokenize_response['tokens']) * TOKEN_MULTIPLIER))
    data = {
        'messages':[
            {'role': 'system', 'content': PROMPT},
            {'role': 'user', 'content': impl}
        ],
        'stream': False,
        'max_tokens': max_tokens,
        'seed': seed,
        'chat_template_kwargs': {
            'enable_thinking': False
        }
    }
    if grammar is not None:
        data['grammar'] = grammar
    response = requests.post(f'{basename}/v1/chat/completions', headers=headers, json=data).json()
    response['uses_grammar'] = grammar is not None
    return response



def main():
    assert(len(sys.argv) == 3)
    model_path = sys.argv[1]
    dataset = load_validated_dataset()
    dataset_len = len(dataset)
    server_info = start_server(model_path)
    basename = server_info['basename']
    api_key = server_info['api_key']
    process = server_info['process']
    
    start_index = 0
    out_path = Path(sys.argv[2])
    counter_path = out_path.with_name(out_path.stem + '_counter.txt')
    if counter_path.exists():
        with open(counter_path, 'r') as f:
            start_index = int(f.read().strip())
    
    counter = open(counter_path, 'w')
    outfile = open(sys.argv[2], 'a')
    if start_index == 0:
        outfile.write('[')
    print(f"Starting from index {start_index} out of {dataset_len} examples.")
    try:
        for index in range(start_index, dataset_len):
            example = dataset[index]
            if example.has_inline_annotations:
                continue
            example_json = {
                'example_id': example.example_id,
                'file_name': example.file_name,
                'includes': example.includes,
                'implementation': example.implementation
            }
            result_grammar = generate_acsl(example, basename, api_key, grammar=GRAMMAR)
            result_no_grammar = generate_acsl(example, basename, api_key, grammar=None)
            example_json['result_grammar'] = result_grammar
            example_json['result_no_grammar'] = result_no_grammar
            outfile.write(json.dumps(example_json))
            if index < dataset_len - 1:
                outfile.write(',\n')
                counter.write(str(index+1))
                counter.flush()
                counter.seek(0)
            else:
                outfile.write(']\n')
            outfile.flush()
    except Exception as e:
        print(f"Error: {e}")
    finally:
        process.terminate()
        outfile.close()
        counter.close()

if __name__ == '__main__':
    main()
