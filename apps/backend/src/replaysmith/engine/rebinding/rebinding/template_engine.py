"""Workflow template synthesis engine that replaces dynamic values with safe placeholders."""

import copy
import re
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse, urlunparse

from replaysmith.engine.ingestion.models.workflow import NormalizedWorkflow
from replaysmith.engine.rebinding.models.dependency import ValueDependency
from replaysmith.engine.rebinding.models.template import (
    TemplatedInteraction,
    TemplatedRequest,
    WorkflowTemplate,
)
from replaysmith.engine.rebinding.models.value_reference import ReferenceLocationType


def unescape_json_pointer_token(token: str) -> str:
    """Unescape RFC 6901 token (~1 -> /, ~0 -> ~)."""
    return token.replace("~1", "/").replace("~0", "~")


def set_value_at_json_pointer(target: Any, pointer: str, value: Any) -> Any:
    """Deeply mutate a JSON object or list at an RFC 6901 JSON pointer."""
    clean_ptr = pointer[1:] if pointer.startswith("#") else pointer
    if not clean_ptr or clean_ptr == "/":
        return value

    tokens = [unescape_json_pointer_token(t) for t in clean_ptr.strip("/").split("/")]
    curr = target

    for idx, token in enumerate(tokens[:-1]):
        if isinstance(curr, dict):
            if token not in curr:
                curr[token] = {}
            curr = curr[token]
        elif isinstance(curr, list):
            try:
                list_idx = int(token)
                curr = curr[list_idx]
            except (ValueError, IndexError):
                return target
        else:
            return target

    last_token = tokens[-1]
    if isinstance(curr, dict):
        curr[last_token] = value
    elif isinstance(curr, list):
        try:
            list_idx = int(last_token)
            if 0 <= list_idx < len(curr):
                curr[list_idx] = value
        except ValueError:
            pass

    return target


class TemplateEngine:
    """Synthesizes derived WorkflowTemplate instances from CanonicalWorkflow and confirmed dependencies."""

    @classmethod
    def synthesize_template(
        cls,
        workflow: NormalizedWorkflow,
        dependencies: List[ValueDependency],
    ) -> WorkflowTemplate:
        """Derive a templated workflow with placeholders replacing consumed dynamic values."""
        # Index confirmed dependencies by consumer interaction ID
        deps_by_consumer: Dict[str, List[ValueDependency]] = {}
        placeholder_mappings: Dict[str, str] = {}

        for dep in dependencies:
            if not dep.is_confirmed or not dep.placeholder:
                continue
            deps_by_consumer.setdefault(dep.consumer_interaction_id, []).append(dep)
            canonical_producer = dep.producer_reference.to_canonical_pointer()
            placeholder_mappings[dep.placeholder] = canonical_producer

        templated_interactions: List[TemplatedInteraction] = []
        total_placeholders = 0

        for interaction in workflow.interactions:
            raw_req = interaction.request
            interaction_deps = deps_by_consumer.get(interaction.interaction_id, [])
            used_placeholders: List[str] = []

            # Deep copy request components to avoid mutating canonical workflow
            req_path = raw_req.path
            templated_url = raw_req.normalized_url
            query_params = [copy.deepcopy(q) for q in raw_req.query_params]
            headers = [copy.deepcopy(h) for h in raw_req.headers]
            cookies = [copy.deepcopy(c) for c in raw_req.cookies]
            body = copy.deepcopy(raw_req.body) if raw_req.body else None

            # Apply dependencies targeting this interaction's request
            for dep in interaction_deps:
                placeholder = dep.placeholder
                if not placeholder:
                    continue

                used_placeholders.append(placeholder)
                ref = dep.consumer_reference

                # 1. URL Path Segment replacement
                if ref.location_type == ReferenceLocationType.URL_PATH_SEGMENT:
                    segments = req_path.strip("/").split("/")
                    if ref.segment_index is not None and 0 <= ref.segment_index < len(segments):
                        segments[ref.segment_index] = placeholder
                        req_path = "/" + "/".join(segments)

                # 2. Query Parameter replacement
                elif ref.location_type == ReferenceLocationType.QUERY_PARAM:
                    occ = 0
                    for q in query_params:
                        if q.name == ref.query_param_name:
                            if occ == ref.query_param_occurrence:
                                q.value = placeholder
                                break
                            occ += 1

                # 3. Header replacement
                elif ref.location_type in (
                    ReferenceLocationType.REQUEST_HEADER,
                    ReferenceLocationType.RESPONSE_HEADER,
                ):
                    for h in headers:
                        if h.name.lower() == (ref.header_name or "").lower():
                            if h.value.lower().startswith("bearer "):
                                h.value = f"Bearer {placeholder}"
                            elif h.value.lower().startswith("basic "):
                                h.value = f"Basic {placeholder}"
                            else:
                                h.value = placeholder
                            break

                # 4. Cookie replacement
                elif ref.location_type == ReferenceLocationType.COOKIE:
                    for c in cookies:
                        if c.name.lower() == (ref.cookie_name or "").lower():
                            c.value = placeholder
                            break

                # 5. Body replacement
                elif body:
                    if (
                        ref.location_type == ReferenceLocationType.JSON_POINTER
                        and body.json_payload is not None
                    ):
                        set_value_at_json_pointer(body.json_payload, ref.path, placeholder)
                    elif (
                        ref.location_type == ReferenceLocationType.FORM_FIELD
                        and body.form_data
                        and ref.form_field_name in body.form_data
                    ):
                        body.form_data[ref.form_field_name] = placeholder
                    elif (
                        ref.location_type == ReferenceLocationType.REQUEST_BODY
                        and body.raw_text
                    ):
                        body.raw_text = placeholder

            # Reconstruct templated_url from req_path and templated query params
            parsed = urlparse(templated_url)
            query_str = "&".join(f"{q.name}={q.value}" for q in query_params) if query_params else ""
            templated_url = urlunparse((
                parsed.scheme,
                parsed.netloc,
                req_path,
                parsed.params,
                query_str,
                parsed.fragment,
            ))

            templated_req = TemplatedRequest(
                request_id=raw_req.request_id,
                sequence_index=raw_req.sequence_index,
                method=raw_req.method,
                original_url=raw_req.original_url,
                templated_url=templated_url,
                url_scheme=raw_req.url_scheme,
                host=raw_req.host,
                port=raw_req.port,
                path=req_path,
                query_params=query_params,
                headers=headers,
                cookies=cookies,
                body=body,
                timestamp=raw_req.timestamp,
                placeholders_used=used_placeholders,
            )

            total_placeholders += len(used_placeholders)

            templated_interactions.append(
                TemplatedInteraction(
                    interaction_id=interaction.interaction_id,
                    sequence_index=interaction.sequence_index,
                    request=templated_req,
                    baseline_response=copy.deepcopy(interaction.response),
                    placeholders_used=used_placeholders,
                )
            )

        return WorkflowTemplate(
            workflow_id=workflow.workflow_id,
            name=f"{workflow.name} (Templated)" if workflow.name else "Workflow Template",
            interactions=templated_interactions,
            total_placeholders=total_placeholders,
            placeholder_mappings=placeholder_mappings,
        )
