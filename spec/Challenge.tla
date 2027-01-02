--------------------------- MODULE Challenge ---------------------------
EXTENDS Naturals

\* One account. Each fresh helper owns one single-use challenge.
CONSTANTS Helpers, Commands
VARIABLES child, pending
vars == <<child, pending>>

Validated == {"accepted", "invalid_code", "2fa_failed"}
Finished == Validated \cup {"timed_out", "exited", "restarted"}
Active == {"requested", "waiting", "validating", "checking_trust"}
Empty == [command |-> "none", phase |-> "unused", notice |-> FALSE,
          writes |-> 0, reply |-> "none"]
NoPending == [c \in Commands |-> "none"]

Init ==
    /\ child = [h \in Helpers |-> Empty]
    /\ pending = NoPending

Mapped == {pending[c] : c \in Commands} \cap Helpers
Live(c) == IF pending[c] = "none" THEN FALSE
           ELSE child[pending[c]].phase = "waiting"

\* A code-less call, or a code with no writable match, starts over.
\* killPendingForAccount sees registered children, not notices in flight.
Start(h, c, hasCode) ==
    /\ child[h].phase = "unused"
    /\ (~hasCode \/ ~Live(c))
    /\ pending' = NoPending
    /\ child' = [i \in Helpers |->
          IF i = h THEN [Empty EXCEPT !.command = c, !.phase = "requested"]
          ELSE IF i \in Mapped /\ child[i].phase = "waiting"
               THEN [child[i] EXCEPT !.phase = "restarted"]
               ELSE child[i]]

\* Python emits 2fa_required and enters the timed stdin read.
Request(h) ==
    /\ child[h].phase = "requested"
    /\ child' = [child EXCEPT ![h].phase = "waiting", ![h].notice = TRUE]
    /\ UNCHANGED pending

\* Node may handle the first line after the helper has already exited.
Register(h) ==
    /\ child[h].notice
    /\ pending' = [pending EXCEPT ![child[h].command] = h]
    /\ child' = [child EXCEPT ![h].notice = FALSE]

\* Node consumes the entry before writing. Timeout/exit can still win
\* before Python reads the pipe, even after the writable check.
Submit(c) ==
    LET h == pending[c] IN
    /\ Live(c)
    /\ pending' = [pending EXCEPT ![c] = "none"]
    /\ child' = [child EXCEPT ![h].writes = @ + 1, ![h].reply = "awaiting"]

Advance(h, phase) ==
    /\ child' = [child EXCEPT ![h].phase = phase]
    /\ UNCHANGED pending

Receive(h) ==
    /\ child[h].phase = "waiting"
    /\ child[h].writes = 1
    /\ Advance(h, "validating")

Validate(h) ==
    /\ child[h].phase = "validating"
    /\ (Advance(h, "invalid_code") \/ Advance(h, "checking_trust"))

CheckTrust(h) ==
    /\ child[h].phase = "checking_trust"
    /\ (Advance(h, "2fa_failed") \/ Advance(h, "accepted"))

Timeout(h) ==
    /\ child[h].phase = "waiting"
    /\ Advance(h, "timed_out")

Exit(h) ==
    /\ child[h].phase \in Active
    /\ Advance(h, "exited")

\* The second line (or close without a result) settles pending.final.
Collect(h) ==
    /\ child[h].reply = "awaiting"
    /\ child[h].phase \in Finished
    /\ child' = [child EXCEPT ![h].reply = child[h].phase]
    /\ UNCHANGED pending

\* Gateway restart loses process handles, buffered notices and waiters.
Restart ==
    /\ pending # NoPending \/ \E h \in Helpers :
          child[h].phase \in Active \/ child[h].notice \/ child[h].reply = "awaiting"
    /\ pending' = NoPending
    /\ child' = [h \in Helpers |->
          [child[h] EXCEPT !.notice = FALSE,
                           !.phase = IF @ \in Active THEN "restarted" ELSE @,
                           !.reply = IF @ = "awaiting" THEN "lost" ELSE @]]

Done == \A h \in Helpers :
    /\ child[h].phase \in Finished
    /\ ~child[h].notice
    /\ child[h].reply # "awaiting"

Next ==
    \/ \E h \in Helpers :
          \/ \E c \in Commands, code \in BOOLEAN : Start(h, c, code)
          \/ Request(h) \/ Register(h) \/ Receive(h) \/ Validate(h)
          \/ CheckTrust(h) \/ Timeout(h) \/ Exit(h) \/ Collect(h)
    \/ \E c \in Commands : Submit(c)
    \/ Restart
    \/ Done /\ UNCHANGED vars

TypeOK ==
    /\ pending \in [Commands -> Helpers \cup {"none"}]
    /\ child \in [Helpers -> [command : Commands \cup {"none"},
         phase : Active \cup Finished \cup {"unused"}, notice : BOOLEAN,
         writes : Nat, reply : Finished \cup {"none", "awaiting", "lost"}]]

MatchingChallenge == \A c \in Commands :
    LET h == pending[c] IN
    h # "none" =>
        /\ child[h].command = c
        /\ ~child[h].notice
        /\ child[h].phase \in {"waiting", "timed_out", "exited"}
        /\ child[h].writes = 0

SingleUse == \A h \in Helpers : child[h].writes <= 1

ValidationNeedsCode == \A h \in Helpers :
    child[h].phase \in Validated \cup {"validating", "checking_trust"} => child[h].writes = 1

ReplyMatchesHelper == \A h \in Helpers :
    /\ (child[h].reply # "none" => child[h].writes = 1)
    /\ (child[h].reply \in Finished => child[h].reply = child[h].phase)
=========================================================================
