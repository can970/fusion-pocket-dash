import unittest
from trip_report import TripReport
from pocket_art import render, ORDER

class TestTrip(unittest.TestCase):
    def test_shutdown_vs_disconnect(self):
        r=TripReport()
        r.observe(1,{'rpm':725,'coolant_c':81,'boost_psi':-8})
        r.observe(2,{'rpm':2300,'coolant_c':84,'boost_psi':3.5,'mil_on':False,'dtc_count':0})
        r.observe(3,{'rpm':0,'speed_kmh':38})
        self.assertNotEqual(r.state,'STOPPED')
        r.observe(6,{})
        self.assertEqual(r.state,'SIGNAL LOST')
        self.assertIn('only have part of the trip',r.speech())
        r.observe(7,{'rpm':0,'speed_kmh':0})
        self.assertEqual(r.state,'STOPPED')
        self.assertEqual(r.peak_c,84)
        self.assertEqual(r.peak_psi,3.5)
        self.assertEqual(len(render(9,r.snapshot(),False).data),12000)
        r.observe(10,{'rpm':750,'coolant_c':80})
        self.assertIsNone(r.peak_psi)

    def test_flags_need_sustained_readings(self):
        r=TripReport()
        hot={'rpm':730,'coolant_c':112,'voltage':11.5}
        r.observe(0,hot)
        r.observe(1,{'rpm':730,'coolant_c':95,'voltage':14})
        self.assertFalse(r.alerts())
        for t in range(2,35):r.observe(t,hot)
        self.assertEqual(r.alerts(),['COOLANT HIGH','VOLTAGE LOW'])
        self.assertIn('voltage stayed low',r.speech())

    def test_missing_fields(self):
        for page in ORDER:
            self.assertEqual(len(render(page,{},False).data),12000)
