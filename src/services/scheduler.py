"""Scheduling service: slot confirmation, rescheduling, conflict checks, and waitlist backfill."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

from src.db.postgres_repo import PostgresRepository, SlotAlreadyBookedError


@dataclass
class ScheduleOutcome:
    action: str
    visit_status: str
    decision_reason: str
    needs_human: bool = False
    escalation_priority: Optional[str] = None
    escalation_reason: Optional[str] = None
    slot_conflict: bool = False
    suggested_slots: Optional[list[str]] = None
    assigned_technician_id: Optional[str] = None
    assigned_slot: Optional[str] = None
    waitlist_id_assigned: Optional[str] = None
    waitlist_customer_id: Optional[str] = None
    waitlist_customer_name: Optional[str] = None


class SchedulerService:
    def __init__(self, pg: PostgresRepository) -> None:
        self.pg = pg

    def confirm_existing_slot(
        self,
        *,
        visit: dict,
        problem_summary: Optional[str] = None,
        address_landmark: Optional[str] = None,
    ) -> ScheduleOutcome:
        """Keep the customer's booked technician/slot confirmed in PostgreSQL."""
        visit_id = visit["visit_id"]
        slot = visit["scheduled_slot"]
        tech_id = visit["technician_id"]
        tech_name = visit.get("technician_name") or tech_id
        target_date: date = visit["scheduled_date"]

        # Update active final_schedule row if it exists; otherwise insert cleanly.
        updated = False
        reason = (
            f"Confirmed {visit_id} for {tech_name} on {target_date} ({slot}) with updated details."
        )
        with self.pg.connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE final_schedule
                    SET status = 'scheduled',
                        source = 'booked',
                        decision_reason = %s,
                        updated_at = NOW()
                    WHERE visit_id = %s AND status = 'scheduled';
                    """,
                    (reason, visit_id),
                )
                updated = cur.rowcount > 0
            conn.commit()

        if not updated:
            try:
                self.pg.insert_schedule_entry(
                    technician_id=tech_id,
                    scheduled_date=target_date,
                    time_slot=slot,
                    customer_id=visit["customer_id"],
                    source="booked",
                    decision_reason=reason,
                    visit_id=visit_id,
                )
            except SlotAlreadyBookedError:
                alternatives = self.pg.suggest_alternative_slots(
                    scheduled_date=target_date,
                    appliance_type=visit["appliance_type"],
                    exclude_slot=slot,
                )
                alt_text = ", ".join(alternatives) if alternatives else "none tomorrow"
                return ScheduleOutcome(
                    action="slot_conflict_handoff",
                    visit_status="pending_human",
                    decision_reason=(
                        f"Slot {slot} already occupied for {tech_name}; sent to human (open: {alt_text})."
                    ),
                    needs_human=True,
                    escalation_priority="high",
                    escalation_reason=f"Requested slot {slot} conflicted with an existing booking.",
                    slot_conflict=True,
                    suggested_slots=alternatives,
                )

        self.pg.update_visit_status(
            visit_id,
            status="confirmed",
            reported_issue=problem_summary,
            address_landmark=address_landmark,
            needs_human=False,
        )
        return ScheduleOutcome(
            action="confirmed_scheduled",
            visit_status="confirmed",
            decision_reason=reason,
            assigned_technician_id=tech_id,
            assigned_slot=slot,
        )

    def reschedule_visit(
        self,
        *,
        visit: dict,
        requested_slot: str,
        problem_summary: Optional[str] = None,
        address_landmark: Optional[str] = None,
    ) -> ScheduleOutcome:
        """Move a visit to requested_slot if capacity exists, else escalate without double-booking."""
        visit_id = visit["visit_id"]
        old_slot = visit["scheduled_slot"]
        target_date: date = visit["scheduled_date"]
        appliance = visit["appliance_type"]

        # Same slot requested -> treat as confirmation of existing booking.
        if requested_slot == old_slot:
            return self.confirm_existing_slot(
                visit=visit,
                problem_summary=problem_summary,
                address_landmark=address_landmark,
            )

        free_techs = self.pg.find_available_technicians_for_slot(
            scheduled_date=target_date,
            time_slot=requested_slot,
            appliance_type=appliance,
            exclude_visit_id=visit_id,
        )
        if not free_techs:
            alternatives = self.pg.suggest_alternative_slots(
                scheduled_date=target_date,
                appliance_type=appliance,
                exclude_slot=requested_slot,
            )
            alt_text = ", ".join(alternatives) if alternatives else "no open slots tomorrow"
            reason = (
                f"Requested slot {requested_slot} is full (3/3 technicians booked); "
                f"escalated to human with alternatives: {alt_text}."
            )
            self.pg.update_visit_status(
                visit_id,
                status="pending_human",
                needs_human=True,
                reported_issue=problem_summary,
                address_landmark=address_landmark,
                notes=reason,
            )
            return ScheduleOutcome(
                action="slot_full_handoff",
                visit_status="pending_human",
                decision_reason=reason,
                needs_human=True,
                escalation_priority="high",
                escalation_reason=f"Requested slot {requested_slot} is full; alternatives: {alt_text}.",
                slot_conflict=True,
                suggested_slots=alternatives,
            )

        chosen_tech = free_techs[0]
        # Free the old slot first so the customer does not hold two active slots.
        freed = self.pg.cancel_active_schedule_for_visit(
            visit_id,
            f"Released old slot {old_slot} because {visit_id} rescheduled to {requested_slot}.",
        )

        reschedule_reason = (
            f"Rescheduled {visit_id} from {old_slot} to {requested_slot} "
            f"with {chosen_tech['full_name']}."
        )
        try:
            self.pg.insert_schedule_entry(
                technician_id=chosen_tech["technician_id"],
                scheduled_date=target_date,
                time_slot=requested_slot,
                customer_id=visit["customer_id"],
                source="rescheduled",
                decision_reason=reschedule_reason,
                visit_id=visit_id,
            )
        except SlotAlreadyBookedError:
            alternatives = self.pg.suggest_alternative_slots(
                scheduled_date=target_date,
                appliance_type=appliance,
                exclude_slot=requested_slot,
            )
            alt_text = ", ".join(alternatives) if alternatives else "no open slots tomorrow"
            reason = (
                f"Concurrent double-booking prevented on {requested_slot}; "
                f"escalated to human (open: {alt_text})."
            )
            self.pg.update_visit_status(visit_id, status="pending_human", needs_human=True, notes=reason)
            return ScheduleOutcome(
                action="slot_conflict_handoff",
                visit_status="pending_human",
                decision_reason=reason,
                needs_human=True,
                escalation_priority="high",
                escalation_reason=reason,
                slot_conflict=True,
                suggested_slots=alternatives,
            )

        self.pg.update_visit_status(
            visit_id,
            status="rescheduled",
            scheduled_slot=requested_slot,
            technician_id=chosen_tech["technician_id"],
            reported_issue=problem_summary,
            address_landmark=address_landmark,
            needs_human=False,
        )

        # Backfill the vacated slot from the waiting list!
        wl_info = self._backfill_freed_slot(freed)
        if wl_info:
            reschedule_reason += (
                f" Backfilled freed {old_slot} with waitlisted {wl_info['customer_name']} ({wl_info['waitlist_id']})."
            )

        return ScheduleOutcome(
            action="rescheduled_and_backfilled" if wl_info else "rescheduled",
            visit_status="rescheduled",
            decision_reason=reschedule_reason[:240],
            assigned_technician_id=chosen_tech["technician_id"],
            assigned_slot=requested_slot,
            waitlist_id_assigned=wl_info["waitlist_id"] if wl_info else None,
            waitlist_customer_id=wl_info["customer_id"] if wl_info else None,
            waitlist_customer_name=wl_info["customer_name"] if wl_info else None,
        )

    def cancel_and_backfill(
        self,
        *,
        visit: dict,
        visit_status: str,
        cancel_reason_prefix: str,
        needs_human: bool = False,
        escalation_priority: Optional[str] = None,
        escalation_reason: Optional[str] = None,
    ) -> ScheduleOutcome:
        """Cancel visit's active slot and immediately try to fill it from waiting list."""
        visit_id = visit["visit_id"]
        freed = self.pg.cancel_active_schedule_for_visit(visit_id, cancel_reason_prefix)
        self.pg.update_visit_status(
            visit_id,
            status=visit_status,
            needs_human=needs_human,
            notes=cancel_reason_prefix,
        )

        wl_info = self._backfill_freed_slot(freed)
        if wl_info:
            decision_reason = (
                f"{cancel_reason_prefix} Freed {freed['time_slot']} filled from waiting list "
                f"with {wl_info['customer_name']} ({wl_info['waitlist_id']})."
            )
            action = "cancelled_and_backfilled"
        else:
            decision_reason = f"{cancel_reason_prefix} No compatible waiting-list customer available."
            action = "cancelled_no_backfill"

        return ScheduleOutcome(
            action=action,
            visit_status=visit_status,
            decision_reason=decision_reason[:240],
            needs_human=needs_human,
            escalation_priority=escalation_priority,
            escalation_reason=escalation_reason,
            waitlist_id_assigned=wl_info["waitlist_id"] if wl_info else None,
            waitlist_customer_id=wl_info["customer_id"] if wl_info else None,
            waitlist_customer_name=wl_info["customer_name"] if wl_info else None,
        )

    def _backfill_freed_slot(self, freed: Optional[dict]) -> Optional[dict]:
        if not freed:
            return None

        techs = {t["technician_id"]: t for t in self.pg.list_technicians(active_only=False)}
        tech = techs.get(freed["technician_id"])
        specialty = tech["specialty"] if tech else ""
        candidate = self.pg.find_compatible_waiting_customer(
            scheduled_date=freed["scheduled_date"],
            time_slot=freed["time_slot"],
            technician_specialty=specialty,
        )
        if not candidate:
            return None

        reason = (
            f"Backfilled freed slot {freed['time_slot']} (priority #{candidate['priority']} "
            f"{candidate['waitlist_id']} - {candidate['appliance_type']})."
        )
        self.pg.assign_waitlist_to_slot(
            waitlist_id=candidate["waitlist_id"],
            technician_id=freed["technician_id"],
            scheduled_date=freed["scheduled_date"],
            time_slot=freed["time_slot"],
            customer_id=candidate["customer_id"],
            reason=reason,
        )
        return candidate
