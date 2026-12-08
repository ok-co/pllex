import PlLex.Basic

namespace PlLex

/-- Same actor and the same condition key, with both an obligation and a prohibition. -/
def conflictsOn (rules : List Rule) (actor : Actor) (key : String) : Bool :=
  let relevant := rules.filter fun rule =>
    rule.actors.contains actor && rule.conditions.any fun cond => cond.key == key
  relevant.any (·.deontic == Deontic.obligation) &&
    relevant.any (·.deontic == Deontic.prohibition)

private def sample (id action : String) (kind : Deontic) : Rule where
  id := id
  unit := "pl:sample/art/1"
  article := "1"
  deontic := kind
  actors := [Actor.employer]
  action := action
  conditions := [{ key := "night_work", text := "praca w porze nocnej" }]
  exceptions := []
  deadlines := []
  citations := []
  source := "przykład"

def checkSamples : List Rule := [
  sample "ob" "require night rest" Deontic.obligation,
  sample "pr" "require night rest" Deontic.prohibition
]

#guard conflictsOn checkSamples Actor.employer "night_work" = true
#guard conflictsOn checkSamples Actor.employer "day_work" = false
#guard conflictsOn checkSamples Actor.employee "night_work" = false

end PlLex
