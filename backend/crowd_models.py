"""JuPedSim model table for the live crowd. Imports jupedsim: only the simulator process, its tests and
scripts/crowd_realism.py import this (never the fog node)."""
from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Callable

import jupedsim as jps

from backend import crowd_rules as cr


@dataclass(frozen=True)
class ModelSpec:
    name: str
    make: Callable[[random.Random], object]  # builds the jps model (AVM draws rng_seed from the rng)
    params: type                             # the *AgentParameters class
    varied: dict[str, float]                 # per-agent parameter -> its jupedsim 1.4.3 default


MODELS: dict[str, ModelSpec] = {
    "cfsm": ModelSpec(
        "cfsm", lambda rng: jps.CollisionFreeSpeedModel(), jps.CollisionFreeSpeedModelAgentParameters,
        {"time_gap": 1.0}),
    "avm": ModelSpec(
        "avm", lambda rng: jps.AnticipationVelocityModel(rng_seed=rng.getrandbits(63)),
        jps.AnticipationVelocityModelAgentParameters,
        {"time_gap": 1.06, "anticipation_time": 1.0, "reaction_time": 0.3,
         "strength_neighbor_repulsion": 8.0, "range_neighbor_repulsion": 0.1}),
    "sfm": ModelSpec(
        "sfm", lambda rng: jps.SocialForceModel(), jps.SocialForceModelAgentParameters,
        {"reaction_time": 0.5, "agent_scale": 2000, "obstacle_scale": 2000, "force_distance": 0.08,
         "mass": 80.0}),
    "cfsm_v3": ModelSpec(
        "cfsm_v3", lambda rng: jps.CollisionFreeSpeedModelV3(), jps.CollisionFreeSpeedModelV3AgentParameters,
        {"time_gap": 1.0, "strength_neighbor_repulsion": 8.0, "range_neighbor_repulsion": 0.1}),
}


def agent_parameters(spec: ModelSpec, rng: random.Random, position, journey_id: int, stage_id: int,
                     desired_speed: float, radius: float) -> object:
    """Per-agent parameters; each varied value is its default x U(0.8, 1.2), drawn in sorted key order."""
    varied = {k: cr.vary(spec.varied[k], rng) for k in sorted(spec.varied)}
    return spec.params(position=position, journey_id=journey_id, stage_id=stage_id,
                       desired_speed=desired_speed, radius=radius, **varied)
