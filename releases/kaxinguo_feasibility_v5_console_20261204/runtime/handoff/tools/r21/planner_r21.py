#!/usr/bin/env python3
"""Standalone public-state request builder; no evaluator, case catalogue or reference verdicts."""
import argparse
from copy import deepcopy
from pathlib import Path
import sys
sys.dont_write_bytecode=True
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE/'parent_r20'))
from full_experiment import PublicRequestBuilder,MODELS,SAMPLING
from prompt_changes import VARIANTS,rewrite_request
from transport import read,wire,atomic,require

class Planner:
    def __init__(self,project,*,builder=None,models=None):
        self.builder=builder or PublicRequestBuilder(project)
        self.models=models or read(HERE/'parent_r20/model_config.json')
    def build(self,state,*,model='qwen36',variant='combined'):
        require(model in MODELS and variant in VARIANTS,'Unknown model/variant')
        old=self.builder.build(state,mode='ask_guard')
        req={**deepcopy(old),**deepcopy(SAMPLING),'model':self.models[model]['model']}
        return rewrite_request(req,variant)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--project',required=True,type=Path);p.add_argument('--state',required=True,type=Path)
    p.add_argument('--model',choices=MODELS,default='qwen36');p.add_argument('--variant',choices=VARIANTS,default='combined');p.add_argument('--output',type=Path)
    a=p.parse_args();data=wire(Planner(a.project).build(read(a.state),model=a.model,variant=a.variant))
    if a.output:atomic(a.output,data)
    else:sys.stdout.buffer.write(data)

if __name__=='__main__':main()
