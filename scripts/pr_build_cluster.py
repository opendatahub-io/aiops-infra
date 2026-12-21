# /// script
# dependencies = ["pyyaml"]
# ///
"""Read the Konflux cluster from the PR PipelineRun supplied on stdin."""

import re
import sys

import yaml


def main():
    try:
        pipeline = yaml.safe_load(sys.stdin)
        if pipeline.get('kind') != 'PipelineRun':
            sys.exit('Expected a Tekton PipelineRun')
        annotations = pipeline['metadata'].get('annotations') or {}
        expression = annotations.get('pipelinesascode.tekton.dev/on-cel-expression', '')
    except (yaml.YAMLError, AttributeError, KeyError, TypeError):
        sys.exit('Invalid PR PipelineRun YAML')

    # Legacy RHOAI triggers without a cluster predicate use P01.
    if 'konflux_cluster' not in expression:
        print('stone-prod-p01')
        return
    matches = re.findall(r'''\bkonflux_cluster\s*==\s*(["'])([\w-]+)\1''', expression)
    if len(matches) != 1 or expression.count('konflux_cluster') != 1:
        sys.exit('Expected one konflux_cluster equality in the PR trigger')
    print(matches[0][1])


if __name__ == '__main__':
    main()
