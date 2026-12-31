"""(question, document, page). document None means the samples do not answer it.

QUESTIONS is the tuning set: the thresholds were set on it. HELDOUT was written before any
meaning search existed and is scored only after the thresholds are fixed. Never edit HELDOUT
after seeing results.
"""

H, M, L = "quillfeather-handbook.pdf", "bt40-mixer-manual.pdf", "marrowgate-lease.pdf"

QUESTIONS: list[tuple[str, str | None, int]] = [
    ("How many vacation days do staff get each year?", H, 2),
    ("Can I take unused holiday into next year?", H, 2),
    ("When do I need a doctor's note?", H, 2),
    ("How long is maternity leave?", H, 2),
    ("What are the core hours?", H, 1),
    ("How long is probation?", H, 1),
    ("Which day must everyone come to the office?", H, 3),
    ("What should I do if my laptop is stolen?", H, 3),
    ("What is the daily limit for food on work trips?", H, 4),
    ("Deadline for submitting expenses?", H, 4),
    ("What notice do I give when I resign?", H, 5),
    ("How much dough can the mixer handle?", M, 1),
    ("What power supply does the motor need?", M, 1),
    ("In what order should ingredients go in?", M, 3),
    ("How often should the belt tension be checked?", M, 4),
    ("What does error E3 mean?", M, 5),
    ("The motor will not start. What should I check?", M, 5),
    ("Are drive belts covered by the warranty?", M, 5),
    ("Can I wash the mixer with a hose?", M, 4),
    ("When is the rent due?", L, 2),
    ("How big is the security deposit?", L, 2),
    ("What happens if I pay rent late?", L, 2),
    ("Am I allowed to have a pet?", L, 3),
    ("Who pays the electricity bill?", L, 3),
    ("How much notice is needed to end the lease?", L, 4),
    ("Can the landlord enter the flat without warning?", L, 4),
    # Not answered anywhere in the samples.
    ("What is the dress code?", None, 0),
    ("Does the company offer a pension plan?", None, 0),
    ("How do I book a meeting room?", None, 0),
    ("What is the price of the mixer?", None, 0),
    ("Can the BT-40 knead frozen butter?", None, 0),
    ("Is there a parking space for the tenant?", None, 0),
    ("Who is responsible for pest control?", None, 0),
    ("What is the boiling point of nitrogen?", None, 0),
    ("How many sick days can I carry over?", None, 0),
    ("Does the warranty cover accidental water damage?", None, 0),
]

HELDOUT: list[tuple[str, str | None, int]] = [
    ("How much notice can I give during the trial period?", H, 1),
    ("How many days a week can I work remotely?", H, 3),
    ("Is there money for a chair for my home office?", H, 3),
    ("Do I get paid for leftover holiday when I leave?", H, 5),
    ("How are expense claims reimbursed?", H, 4),
    ("Do I need approval before booking a flight?", H, 4),
    ("What happens if someone harasses a colleague?", H, 5),
    ("How long must the mixer rest between batches?", M, 3),
    ("What should I do when the machine shows E3?", M, 5),
    ("What grease goes on the bowl drive gear?", M, 4),
    ("Who may operate the machine?", M, 2),
    ("What is the volume of the bowl?", M, 1),
    ("When does the lease start?", L, 1),
    ("Can I smoke on the balcony?", L, 3),
    ("Who fixes a leaking pipe inside the wall?", L, 4),
    ("Can I rent the flat to someone else?", L, 3),
    ("How soon do I get my deposit back?", L, 2),
    # Not answered anywhere in the samples.
    ("Is the office closed on public holidays?", None, 0),
    ("What is the salary band for a junior analyst?", None, 0),
    ("Which flour brand should I use in the mixer?", None, 0),
    ("Does the mixer come with a spare bowl?", None, 0),
    ("Can the tenant install a satellite dish?", None, 0),
    ("Is the deposit kept in an interest-bearing account?", None, 0),
    ("How loud is the mixer in decibels?", None, 0),
]
