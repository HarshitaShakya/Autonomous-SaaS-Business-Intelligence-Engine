"""Standalone CLI Runner for the Multi-Speed Live Data & Agent Loop."""

import argparse
import signal
import time

try:
    from loguru import logger
except ImportError:
    import logging
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
    logger = logging.getLogger("live_generator.run_loop")

from live_generator.orchestrator import RealtimeOrchestrator


def main():
    parser = argparse.ArgumentParser(description="Multi-Speed Live SaaS BI Simulator")
    parser.add_argument("--scenario", type=str, default=None, help="Scenario (normal, churn_spike, payment_failure, etc.)")
    parser.add_argument("--speed", type=str, default="normal", help="Speed preset (slow, normal, fast, presentation)")
    parser.add_argument("--presentation", action="store_true", help="Enable deterministic presentation mode")
    args = parser.parse_args()

    orch = RealtimeOrchestrator()
    if args.scenario:
        orch.generator.set_simulation_control(scenario=args.scenario, is_running=1)
    orch.apply_preset(speed_preset=args.speed, presentation_mode=args.presentation)
    orch.start()

    logger.info("Multi-speed live loop running. Press Ctrl+C to stop.")
    try:
        while True:
            time.sleep(5)
            snap = orch.get_realtime_snapshot()
            biz = snap["kpis"].get("business", {})
            logger.info(
                f"Clock={snap['display_clock']} | MRR=${biz.get('mrr', 0):,.0f} | "
                f"Active={biz.get('active_customers', 0)} | AtRisk={biz.get('at_risk_customers', 0)} | "
                f"Events={snap['kpis'].get('total_events_emitted', 0)}"
            )
    except KeyboardInterrupt:
        logger.info("Stopping live orchestrator...")
        orch.stop()


if __name__ == "__main__":
    main()
