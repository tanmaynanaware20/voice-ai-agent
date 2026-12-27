"""Prompts and exact script messages for the Calling Agent."""

from src.config import EXACT_CALL_PROMPT

CALLING_GREETING = EXACT_CALL_PROMPT

REPLY_CONFIRM = (
    "Thank you for confirming tomorrow's visit. "
    "Please share your appliance problem, address landmark, and preferred time slot "
    "(09:00-11:00, 11:00-13:00, 14:00-16:00, or 16:00-18:00). You may reply in English or Hindi."
)

REPLY_CANCEL = (
    "Understood. We have cancelled tomorrow's repair visit and will notify our team. "
    "Thank you for letting us know in advance."
)

REPLY_RESCHEDULE = (
    "Sure, let's reschedule your visit. "
    "Please share the appliance problem, address landmark, and your preferred time slot "
    "(09:00-11:00, 11:00-13:00, 14:00-16:00, or 16:00-18:00). You may reply in English or Hindi."
)

REPLY_WRONG_KEY = (
    "Invalid choice. Please press 1 to confirm tomorrow's visit, 2 to cancel, or 3 to reschedule."
)

REPLY_WRONG_KEY_FINAL = (
    "We still did not receive a valid option. "
    "I have saved your response and requested a human team member to follow up with you."
)

REPLY_NO_ANSWER = (
    "No answer received. Your call attempt has been logged and we will schedule a retry or human follow-up."
)

REPLY_BLOCKED_DND = (
    "Call blocked automatically: this customer is registered on the Do-Not-Call list."
)

REPLY_DND_CONFIRMED = (
    "We apologize for the inconvenience. We have marked your number as Do Not Call "
    "and will not contact you again. Have a good day."
)

REPLY_EMERGENCY = (
    "Safety alert: Please turn off the appliance and switch off its power supply immediately. "
    "Do not use or open it. I am escalating this to our emergency human support team right now."
)
