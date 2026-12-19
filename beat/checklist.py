"""The counter conversation, as a checklist. Never more than five items.

The brief describes the same five beats at every counter: review the month,
find what is holding them back, agree help, collect, get the next order.
What differs by outlet type is what each beat means in practice, so each type
gets its own wording and its own set of quick-pick options.

These lists are my best guess at what a distributor would ask; the business
should replace them. They live in this one file for that reason.

Item kinds (the UI renders each as one tap-friendly control):
  review   read-only card with the numbers, plus "talked it through" tick
  choice   pick one or more chips, optional note
  money    rupee amount field (collection)
  units    number field (order)
"""

MAX_ITEMS = 5

_BLOCKERS = {
    "General Trade": ["Margin too thin", "Stock not available", "Customers want other brands",
                      "Cash tight", "Slow-moving stock", "No issue"],
    "Mobile Specialist": ["Margin too thin", "Model not available", "Delivery delays",
                          "Competitor scheme", "Cash tight", "No issue"],
    "Premium Reseller": ["Allocation too low", "Colour/storage not available", "Display not up to the mark",
                         "Competitor offer", "Cash tight", "No issue"],
    "Multi-Yard": ["Stock held at yard", "Branch ordering separately", "Cash tight",
                   "Scheme unclear", "Delivery delays", "No issue"],
}
_HELP = {
    "General Trade": ["Scheme explained", "Faster delivery", "Credit review", "Demo unit", "Nothing needed"],
    "Mobile Specialist": ["Model allocation", "Scheme explained", "Faster delivery", "Demo unit", "Nothing needed"],
    "Premium Reseller": ["Display / POSM fix", "Priority allocation", "Launch-day stock", "Staff training", "Nothing needed"],
    "Multi-Yard": ["Single order for all branches", "Scheme explained", "Faster delivery", "Credit review", "Nothing needed"],
}
_FOURTH = {  # the fourth beat is 'collect' if they owe us money, else a type-specific look
    "General Trade": ("Walk the shelf", "Is iPhone visible and priced? Anything gathering dust?"),
    "Mobile Specialist": ("Check the iPhone range", "Which models are missing or running low?"),
    "Premium Reseller": ("Check the display", "Is the iPhone display clean, current and to norms?"),
    "Multi-Yard": ("Check stock across branches", "How many units on hand at each branch?"),
}


def build(outlet_type, credit_days, snapshot):
    """Return the ordered checklist (max 5) for one counter.

    snapshot supplies numbers for the review card; the list never depends on
    anything the BDM has to type to see it.
    """
    t = outlet_type if outlet_type in _BLOCKERS else "General Trade"
    items = [
        {"id": "review", "kind": "review", "title": "Go through last month",
         "prompt": "Show the owner how the shop did against last month.", "facts": snapshot},
        {"id": "blocker", "kind": "choice", "multi": True, "title": "What is holding them back?",
         "prompt": "Ask. Do not suggest.", "options": _BLOCKERS[t]},
        {"id": "help", "kind": "choice", "multi": True, "title": "What will we do to help?",
         "prompt": "Only promise what you can deliver.", "options": _HELP[t]},
    ]
    if credit_days:   # credit customers can owe us; COD cannot
        items.append({"id": "collect", "kind": "money", "title": "Collect what is owed",
                      "prompt": f"Credit terms: {credit_days} days. Enter the amount collected (0 if none)."})
    else:
        title, prompt = _FOURTH[t]
        items.append({"id": "look", "kind": "choice", "multi": False, "title": title, "prompt": prompt,
                      "options": ["All good", "Needs attention"]})
    items.append({"id": "order", "kind": "units", "title": "Get the next order",
                  "prompt": "Units agreed today (0 if none)."})
    assert len(items) <= MAX_ITEMS
    return items
