import unittest
from pathlib import Path
import sys
import io
import zipfile
import base64
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from service import ChargingService, ServiceError, STATUS_CHARGING, STATUS_WAITING


class ChargingServiceTests(unittest.TestCase):
    def setUp(self):
        self.service = ChargingService(None)
        self.service.reset_system(keep_config=False, preserve_users=False)

    def register_user(self, name, car=None, capacity=200):
        car_id = car or name.upper()
        self.service.register(name, "pw", car_id, capacity)
        return name

    def test_queue_number_generation_by_mode(self):
        self.register_user("u1", "V1")
        self.register_user("u2", "V2")
        self.register_user("u3", "V3")
        r1 = self.service.create_request("u1", "F", 20)["request"]
        r2 = self.service.create_request("u2", "T", 20)["request"]
        r3 = self.service.create_request("u3", "F", 20)["request"]
        self.assertEqual(r1["queue_number"], "F1")
        self.assertEqual(r2["queue_number"], "T1")
        self.assertEqual(r3["queue_number"], "F2")

    def test_waiting_area_capacity_limit(self):
        self.service.update_config({"waiting_area_size": 1})
        for pile in self.service.state["piles"].values():
            pile["enabled"] = False
        self.register_user("u1", "V1")
        self.register_user("u2", "V2")
        self.service.create_request("u1", "F", 20)
        with self.assertRaises(ServiceError):
            self.service.create_request("u2", "F", 20)

    def test_normal_dispatch_selects_shortest_completion_pile(self):
        self.register_user("u1", "V1")
        self.register_user("u2", "V2")
        self.service.create_request("u1", "F", 100)
        status = self.service.create_request("u2", "F", 10)["request"]
        self.assertEqual(status["pile_id"], "F2")

    def test_charging_progress_changes_with_simulated_time(self):
        self.register_user("u1", "V1")
        self.service.create_request("u1", "F", 30)
        self.service.advance_time(30)
        status = self.service.request_status("u1")["request"]
        self.assertEqual(status["status"], STATUS_CHARGING)
        self.assertAlmostEqual(status["session_kwh"], 15.0, places=2)
        self.assertAlmostEqual(status["current_total_fee"], 18.0, places=2)

    def test_cross_valley_flat_billing(self):
        self.register_user("u1", "V1")
        self.service.set_time("06:30")
        self.service.create_request("u1", "F", 60)
        self.service.advance_time(120)
        bills = self.service.user_bills("u1")
        self.assertEqual(len(bills), 1)
        self.assertAlmostEqual(bills[0]["charged_kwh"], 60.0, places=2)
        self.assertAlmostEqual(bills[0]["charge_fee"], 37.5, places=2)
        self.assertAlmostEqual(bills[0]["service_fee"], 48.0, places=2)

    def test_modify_waiting_mode_regenerates_queue_number_and_amount_keeps_valid(self):
        for pile in self.service.state["piles"].values():
            pile["enabled"] = False
        self.register_user("u1", "V1")
        self.service.create_request("u1", "T", 20)
        status = self.service.modify_request("u1", mode="F", requested_kwh=35)["request"]
        self.assertEqual(status["status"], STATUS_WAITING)
        self.assertEqual(status["queue_number"], "F1")
        self.assertEqual(status["requested_kwh"], 35.0)

    def test_modify_in_charging_area_fails(self):
        self.register_user("u1", "V1")
        self.service.create_request("u1", "F", 20)
        with self.assertRaises(ServiceError):
            self.service.modify_request("u1", requested_kwh=10)

    def test_cancel_waiting_vehicle(self):
        for pile in self.service.state["piles"].values():
            pile["enabled"] = False
        self.register_user("u1", "V1")
        self.service.create_request("u1", "F", 20)
        status = self.service.cancel_or_end("u1", "用户取消")
        self.assertEqual(status["status"], "已取消")
        self.assertEqual(self.service.user_bills("u1"), [])

    def test_finish_charging_vehicle_generates_bill(self):
        self.register_user("u1", "V1")
        self.service.create_request("u1", "F", 30)
        self.service.advance_time(10)
        self.service.cancel_or_end("u1", "用户结束")
        bills = self.service.user_bills("u1")
        self.assertEqual(len(bills), 1)
        self.assertEqual(bills[0]["reason"], "用户结束")
        self.assertGreater(bills[0]["charged_kwh"], 0)

    def test_fault_generates_interruption_bill_and_priority_reschedules(self):
        self.register_user("u1", "V1")
        self.register_user("u2", "V2")
        self.register_user("u3", "V3")
        self.service.create_request("u1", "F", 60)
        self.service.create_request("u2", "F", 60)
        self.service.create_request("u3", "F", 60)
        self.service.advance_time(10)
        self.service.set_pile_action("F1", "fault")
        bills = self.service.user_bills("u1")
        self.assertEqual(bills[-1]["reason"], "充电桩故障中断")
        self.assertTrue(self.service.state["piles"]["F1"]["fault"])
        self.assertIn("R000001", self.service.state["piles"]["F2"]["queue"])

    def test_time_order_fault_dispatch_orders_noncharging_by_queue_number(self):
        self.service.update_config({"fault_strategy": "time_order"})
        for idx in range(1, 5):
            self.register_user(f"u{idx}", f"V{idx}")
            self.service.create_request(f"u{idx}", "F", 60)
        self.service.set_pile_action("F1", "fault")
        f2_queue = [self.service.state["requests"][rid]["queue_number"] for rid in self.service.state["piles"]["F2"]["queue"]]
        self.assertEqual(f2_queue[0], "F2")
        self.assertEqual(f2_queue[1:], sorted(f2_queue[1:], key=lambda q: int(q[1:])))

    def test_recover_redispatches_waiting_tail_to_recovered_pile(self):
        for idx in range(1, 5):
            self.register_user(f"u{idx}", f"V{idx}")
            self.service.create_request(f"u{idx}", "F", 60)
        self.service.set_pile_action("F1", "fault")
        self.service.set_pile_action("F1", "recover")
        self.assertFalse(self.service.state["piles"]["F1"]["fault"])
        self.assertTrue(self.service.state["piles"]["F1"]["queue"])

    def test_single_extension_dispatch_orders_multiple_waiting_cars(self):
        self.service.update_config({"dispatch_mode": "single", "charging_queue_len": 2})
        for pile in self.service.state["piles"].values():
            pile["enabled"] = False
        amounts = [90, 10, 70, 20]
        for idx, amount in enumerate(amounts, 1):
            self.register_user(f"u{idx}", f"V{idx}")
            self.service.create_request(f"u{idx}", "F", amount)
        for pile in self.service.state["piles"].values():
            pile["enabled"] = True
        self.service._dispatch_all()
        fast_queues = [self.service.state["piles"][pid]["queue"] for pid in ("F1", "F2")]
        self.assertEqual(sum(len(queue) for queue in fast_queues), 4)
        for queue in fast_queues:
            kwh = [self.service.state["requests"][rid]["requested_kwh"] for rid in queue]
            self.assertEqual(kwh, sorted(kwh))

    def test_batch_extension_dispatch_plans_all_cars_without_overflowing_active_queues(self):
        self.service.update_config({"dispatch_mode": "batch"})
        required = self.service._batch_required_count()
        for idx in range(1, required + 1):
            self.register_user(f"u{idx}", f"V{idx}")
            self.service.create_batch_request(f"u{idx}", 10 + idx)
        max_len = int(self.service.state["config"]["charging_queue_len"])
        self.assertEqual(len(self.service.state["waiting"]["B"]), 0)
        active_count = sum(len(pile["queue"]) for pile in self.service.state["piles"].values())
        backlog_count = sum(len(queue) for queue in self.service.state["batch_backlog"].values())
        self.assertTrue(all(len(pile["queue"]) <= max_len for pile in self.service.state["piles"].values()))
        self.assertEqual(active_count + backlog_count, required)
        planned_piles = [pile_id for pile_id, items in self.service.state["batch"]["plan"].items() if items]
        self.assertGreaterEqual(len(planned_piles), 3)
        self.service.advance_time(1000)
        self.assertTrue(self.service.is_idle())
        self.assertEqual(len(self.service.state["bills"]), required)

    def test_server_account_can_view_server_overview(self):
        login = self.service.login("server", "server")
        self.assertEqual(login["user"]["role"], "server")
        overview = self.service.server_overview()
        self.assertTrue(any(user["username"] == "server" for user in overview["users"]))
        self.assertIn("server_functions", overview)
        self.assertIn("queue_numbers", overview)
        self.assertEqual(len(overview["monitoring"]["piles"]), 5)

    def test_report_statistics_from_bills(self):
        self.register_user("u1", "V1")
        self.service.create_request("u1", "F", 30)
        self.service.advance_time(60)
        reports = self.service.reports("day")
        self.assertEqual(len(reports), 1)
        self.assertEqual(reports[0]["sessions"], 1)
        self.assertAlmostEqual(reports[0]["kwh"], 30.0, places=2)

    def test_demo_event_script_execution(self):
        self.service.demo_reset()
        first = self.service.demo_step()
        second = self.service.demo_step()
        self.assertIn("(A,V1,T,40)", first["事件"])
        self.assertIn("(A,V2,T,30)", second["事件"])
        self.assertEqual(self.service.state["demo"]["index"], 2)
        self.assertEqual(len(self.service.state["demo"]["snapshots"]), 2)

    def test_demo_change_event_supports_mode_and_amount_semantics(self):
        for pile in self.service.state["piles"].values():
            pile["enabled"] = False
        self.service.execute_event("(A,V1,F,30)", "06:00")
        self.service.execute_event("(C,V1,T,-1)", "06:05")
        req = self.service._active_request_for_user("V1")
        self.assertEqual(req["mode"], "T")
        self.assertEqual(req["requested_kwh"], 30.0)
        self.assertTrue(req["queue_number"].startswith("T"))

        queue_number = req["queue_number"]
        self.service.execute_event("(C,V1,O,50)", "06:10")
        req = self.service._active_request_for_user("V1")
        self.assertEqual(req["mode"], "T")
        self.assertEqual(req["requested_kwh"], 50.0)
        self.assertEqual(req["queue_number"], queue_number)

        self.service.execute_event("(C,V1,F,60)", "06:15")
        req = self.service._active_request_for_user("V1")
        self.assertEqual(req["mode"], "F")
        self.assertEqual(req["requested_kwh"], 60.0)
        self.assertTrue(req["queue_number"].startswith("F"))

    def test_demo_timeline_single_event_tracks_exact_index(self):
        self.service.demo_reset()
        snapshot = self.service.demo_step(2)
        self.assertIn("(A,V3,F,100)", snapshot["事件"])
        self.assertEqual(self.service.state["demo"]["executed_indices"], [2])
        self.assertEqual(self.service.state["demo"]["index"], 0)
        self.service.demo_step()
        self.assertEqual(self.service.state["demo"]["executed_indices"], [0, 2])
        self.assertEqual(self.service.state["demo"]["index"], 1)

    def test_demo_run_range_executes_default_events_in_time_window(self):
        self.service.demo_reset()
        snapshots = self.service.demo_run_range("06:00", "06:10")
        self.assertEqual(len(snapshots), 3)
        self.assertEqual([row["事件"] for row in snapshots], ["(A,V1,T,40)", "(A,V2,T,30)", "(A,V3,F,100)"])
        self.assertEqual(self.service.state["demo"]["executed_indices"], [0, 1, 2])
        self.assertEqual(self.service.state["demo"]["index"], 3)

    def test_demo_event_order_defaults_to_advance_first_at_same_clock(self):
        self.service.demo_reset()
        for index in range(27):
            self.service.demo_step(index)
        t2_queue = [self.service.state["requests"][rid]["car_id"] for rid in self.service.state["piles"]["T2"]["queue"]]
        priority_t = [self.service.state["requests"][rid]["car_id"] for rid in self.service.state["priority_backlog"]["T"]]
        self.assertEqual(t2_queue, ["V8", "V18", "V25"])
        self.assertEqual(priority_t, ["V1", "V17", "V24"])

    def test_demo_event_order_can_run_event_before_same_clock_completions(self):
        self.service.update_config({"event_order": "event_first"})
        self.service.demo_reset()
        self.assertEqual(self.service.state["config"]["event_order"], "event_first")
        for index in range(27):
            self.service.demo_step(index)
        t2_queue = [self.service.state["requests"][rid]["car_id"] for rid in self.service.state["piles"]["T2"]["queue"]]
        waiting_t = [self.service.state["requests"][rid]["car_id"] for rid in self.service.state["waiting"]["T"]]
        priority_t = [self.service.state["requests"][rid]["car_id"] for rid in self.service.state["priority_backlog"]["T"]]
        self.assertEqual(t2_queue, ["V8", "V18", "V1"])
        self.assertEqual(waiting_t, ["V25"])
        self.assertEqual(priority_t, ["V17", "V24"])

    def test_snapshots_xlsx_matches_acceptance_template_shape(self):
        self.service.demo_reset()
        self.service.demo_step()
        self.service.demo_step()
        content = self.service.snapshots_xlsx()
        values = self._xlsx_values(content, "xl/worksheets/sheet2.xml")
        self.assertEqual(values["A3"], "0.25")
        self.assertEqual(values["B3"], "(A,V1,T,40)")
        self.assertEqual(values["E3"], "(V1,0.00,0.00)")
        self.assertEqual(values["E4"], "-")
        self.assertEqual(values["A6"], "0.25347222222222221")
        self.assertEqual(values["B6"], "(A,V2,T,30)")
        self.assertEqual(values["E6"], "(V1,0.83,1.00)")
        self.assertEqual(values["F6"], "(V2,0.00,0.00)")
        self.assertEqual(values.get("H3", ""), "")
        self.assertEqual(values["A129"], "1:35+1")
        self.assertEqual(values["B129"], "调度结束")

    def test_uploaded_acceptance_template_drives_timeline_and_export(self):
        content = self._custom_acceptance_template([
            (3, "07:00", "(A,V1,F,10)"),
            (6, "07:05", "(A,V2,T,20)"),
        ])
        result = self.service.load_demo_template("custom.xlsx", base64.b64encode(content).decode("ascii"))
        self.assertEqual(result["template"]["event_count"], 2)
        events = self.service.demo_events()
        self.assertEqual([(item["time"], item["event"]) for item in events], [
            ("07:00", "(A,V1,F,10)"),
            ("07:05", "(A,V2,T,20)"),
        ])
        self.assertEqual(self.service.state["config"]["start_time"], "07:00")

        snapshots = self.service.demo_run_all()
        self.assertEqual(len(snapshots), 2)
        self.assertEqual(self.service.state["demo"]["index"], 2)
        exported = self.service.snapshots_xlsx()
        values = self._xlsx_values(exported, "xl/worksheets/sheet2.xml")
        self.assertEqual(values["A3"], "07:00")
        self.assertEqual(values["B3"], "(A,V1,F,10)")
        self.assertEqual(values["A6"], "07:05")
        self.assertEqual(values["B6"], "(A,V2,T,20)")
        self.assertEqual(values["C3"], "(V1,0.00,0.00)")
        self.assertEqual(values["E6"], "(V2,0.00,0.00)")

    def _xlsx_values(self, content: bytes, sheet_path: str) -> dict[str, str]:
        ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            shared = []
            if "xl/sharedStrings.xml" in zf.namelist():
                shared_xml = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                for item in shared_xml.findall("m:si", ns):
                    shared.append("".join((text.text or "") for text in item.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t")))
            sheet = ET.fromstring(zf.read(sheet_path))
        values = {}
        for cell in sheet.findall(".//m:c", ns):
            ref = cell.attrib["r"]
            if cell.attrib.get("t") == "inlineStr":
                values[ref] = "".join((text.text or "") for text in cell.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t"))
                continue
            node = cell.find("m:v", ns)
            if node is None:
                values[ref] = ""
                continue
            value = node.text or ""
            values[ref] = shared[int(value)] if cell.attrib.get("t") == "s" else value
        return values

    def _custom_acceptance_template(self, rows: list[tuple[int, str, str]]) -> bytes:
        template_path = ROOT / "files" / "作业验收用例.xlsx"
        ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
        ET.register_namespace("", ns)
        with zipfile.ZipFile(template_path, "r") as source:
            sheet_path = "xl/worksheets/sheet2.xml"
            sheet = ET.fromstring(source.read(sheet_path))
            sheet_data = sheet.find(f"{{{ns}}}sheetData")
            row_map = {int(row.attrib["r"]): row for row in sheet_data.findall(f"{{{ns}}}row")}
            for row_number in range(3, 129, 3):
                row = row_map[row_number]
                self._set_test_xlsx_cell(row, "A", "")
                self._set_test_xlsx_cell(row, "B", "")
                for offset in range(3):
                    target = row_map[row_number + offset]
                    for col in "CDEFGH":
                        self._set_test_xlsx_cell(target, col, "")
            for row_number, clock, event in rows:
                self._set_test_xlsx_cell(row_map[row_number], "A", clock)
                self._set_test_xlsx_cell(row_map[row_number], "B", event)
            rendered = ET.tostring(sheet, encoding="utf-8", xml_declaration=True)
            output = io.BytesIO()
            with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as target:
                for item in source.infolist():
                    data = rendered if item.filename == sheet_path else source.read(item.filename)
                    target.writestr(item, data)
            return output.getvalue()

    def _set_test_xlsx_cell(self, row: ET.Element, column: str, value: str) -> None:
        ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
        ref = f"{column}{row.attrib['r']}"
        cell = None
        for candidate in row.findall(f"{{{ns}}}c"):
            if candidate.attrib.get("r") == ref:
                cell = candidate
                break
        if cell is None:
            cell = ET.SubElement(row, f"{{{ns}}}c", {"r": ref})
        for child in list(cell):
            cell.remove(child)
        if value == "":
            cell.attrib.pop("t", None)
            return
        cell.attrib["t"] = "inlineStr"
        inline = ET.SubElement(cell, f"{{{ns}}}is")
        text = ET.SubElement(inline, f"{{{ns}}}t")
        text.text = value


if __name__ == "__main__":
    unittest.main()
