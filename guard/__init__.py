"""Command policy, reversible changes and isolated execution."""

from daemon.schema import Risk


def effective_risk(model_risk: Risk, ast_risk: Risk) -> Risk:
    return max(model_risk, ast_risk, key=list(Risk).index)
