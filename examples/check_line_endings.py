"""Check equivalence of two line-ending transducer models."""
from collections import deque
import json


def reference_step(pending_cr, char):
    """Delay CR until the next input reveals whether it is part of CRLF."""
    if pending_cr and char == "\n":
        return False, "\n"
    prefix = "\n" if pending_cr else ""
    return (True, prefix) if char == "\r" else (False, prefix + char)


def optimized_step(consume_lf, char):
    """Emit LF for CR immediately and absorb the next LF when present."""
    if char == "\r":
        return True, "\n"
    return False, "" if consume_lf and char == "\n" else char


def compare(candidate):
    """Explore reachable state pairs, retaining unmatched output for each prefix."""
    queue = deque([(False, False, "", "", "")])
    explored = set()
    transitions = 0
    while queue:
        ref_state, candidate_state, left, right, prefix = queue.popleft()
        # Ending the input here flushes a pending CR only in the reference.
        if left + ("\n" if ref_state else "") != right:
            return {"equivalent": False, "counterexample": prefix}
        pair = (ref_state, candidate_state)
        if pair in explored:
            continue
        # Equal final output fixes the output delay for each state pair.
        explored.add(pair)
        for char in ("\r", "\n", "x"):
            next_ref, reference_output = reference_step(ref_state, char)
            next_candidate, candidate_output = candidate(candidate_state, char)
            output_a, output_b = left + reference_output, right + candidate_output
            shared = 0
            while shared < min(len(output_a), len(output_b)) and output_a[shared] == output_b[shared]:
                shared += 1
            queue.append((next_ref, next_candidate, output_a[shared:], output_b[shared:], prefix + char))
            transitions += 1
    return {"equivalent": True, "state_pairs": len(explored), "transitions": transitions}


def main():
    measured = compare(optimized_step)
    negative = compare(lambda _, char: optimized_step(False, char))
    print(json.dumps({"newline_model": measured, "negative_control": negative}, sort_keys=True))
    return 0 if measured["equivalent"] and negative == {"equivalent": False, "counterexample": "\r\n"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
