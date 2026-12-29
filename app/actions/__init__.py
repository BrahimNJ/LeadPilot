"""Proposals: the agent prepares CRM actions, a person approves them, then they run.

The agent never writes on its own. It reads a contact's record and proposes a few actions
(a task, a note, a draft email, a deal moved on); the pipeline rules check each one; the
workflow pauses until a person approves some, rejects them, or asks for another try; only
then are the approved ones carried out, after a second check of the rules.
"""
