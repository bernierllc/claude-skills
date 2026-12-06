# adversarial-review reference: design-reset

Read when a round is the third to raise P0/P1 in the same area, and until that design reset has ended. Moved verbatim from `SKILL.md` 2.9.0; every rule here binds exactly as it did there.

### DESIGN RESET (three rounds of P0/P1 in the same area)

On the third round that raises P0/P1 in the same area, stop reviewing line by line. Write in the PR what requirement the area is failing to meet and why three rounds did not converge, then choose one:

- **(a) Simplify** the area so the failing class cannot occur.
- **(b) Split** it into a plan file with its own steps.
- **(c) Change the requirement.**

A design reset is not a waiver: P0/P1 still block, no gate is skipped, and nothing merges automatically. Two limits keep it from erasing the finding that blocks:

- The reset ends only when every outstanding P0/P1 from the three rounds has a recorded disposition, verified on the current head (fixed, or withdrawn by the reviewer with a stated reason). "No new P0/P1" is not enough: it says nothing about the old ones.
- Option (c) needs the written approval of the owner of the requirement being changed, recorded in the PR, and may never remove or weaken a security, merge-gate or contract requirement. A requirement held by another owner (a plan step, an interface contract, a guard test) is changed by that owner, not by the author of the PR that failed it.
