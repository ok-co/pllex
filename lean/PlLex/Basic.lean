/-
The schema for a statutory rule.

A rule is one deontic statement read out of a single unit of an act: an
obligation, a prohibition, a permission, a definition, an empowerment, or a
declaration. Conditions, deadlines, exceptions and citations stay attached to
that statement so a later check can compare two rules without looking them up
in the prose.
-/

namespace PlLex

inductive Actor where
  | employer
  | employee
  | youngEmployee
  | pregnantEmployee
  | employeeParent
  | tradeUnion
  | labourInspector
  | establishment
  | minister
  | court
  | other (name : String)
  deriving DecidableEq, Repr, Inhabited

inductive Deontic where
  | obligation
  | prohibition
  | permission
  | definition
  | empowerment
  | declaration
  deriving DecidableEq, Repr, Inhabited

structure Condition where
  key : String
  text : String
  deriving DecidableEq, Repr

structure Deadline where
  text : String
  deriving Repr

structure Citation where
  raw : String
  target : Option String
  deriving Repr

structure Rule where
  id : String
  unit : String
  article : String
  deontic : Deontic
  actors : List Actor
  action : String
  conditions : List Condition
  exceptions : List String
  deadlines : List Deadline
  citations : List Citation
  source : String
  deriving Repr

end PlLex
