"""The close reasons /todo writes on a ticket's bead: one a plan cancelled it with, and one a spike
answered with. /todo's sync writes them and the board's plan rules read them back, so the words live
here, in the folder both load and neither imports the other through.
"""

PLAN_CANCEL = "Cancelled by the plan: "
SPIKE_ANSWERED = "Spike answered: "
