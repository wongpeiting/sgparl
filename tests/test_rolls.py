"""Printed attendance rolls, including the oldest Assembly and late V1 layouts."""
from sgparl.pre2012 import parse_attendance


def roll(html):
    return [(row["member_name"], row["is_present"]) for row in parse_attendance(html)]


def test_assembly_honours_postnominals_and_explicit_absence():
    rows = roll("""
        <div>PRESENT:</div>
        <br>The Honourable Mr SPEAKER (Sir Anwar Ali, O.B.E.).
        <br>The Honourable Inche Ahmad
              Bin Ali (North), Minister for Trade.
        <br>The Honourable Mr A. M. Chan, Q.C., Attorney-General (ex-officio).
        <br>Column: 49<br>Mr Lim, J.P. (East).
        <div>ABSENT:</div><br>The Honourable Mr M. K. Lee, C.M.G. (South).
        <h4>PERMISSION TO MEMBERS TO BE ABSENT</h4>
        <p>Mr Another (Central).</p>""")
    assert rows == [("Anwar Ali", True), ("Ahmad Bin Ali", True), ("A. M. Chan", True),
                    ("Lim", True), ("M. K. Lee", False)]


def test_portfolio_wrap_across_column_and_absences_on_another_page():
    rows = roll("""<html><body><p>Present:</p>
        <p>Mr SPEAKER (Mr Ong Kai (East)).</p>
        <p>RAdm [NS] Li Ming (West), Minister for</p>
        <p>Column: 786</p>Education and Minister for Trade.
        <br>Assoc. Prof.Lee Ming (South).
        </body></html><html><body><p>Page: 43</p>
        <h2>Absent:</h2><li>Asst Prof Elaine Ng (Nominated Member).</li>
        <p>Page: 44</p><li>Mr C. Tan (West).</li></body></html>
        <html><body>Mr Other (Central): I am present.</body></html>""")
    assert rows == [("Ong Kai", True), ("Li Ming", True), ("Lee Ming", True),
                    ("Elaine Ng", False), ("C. Tan", False)]


def test_damaged_lines_do_not_end_roll_or_leak_speeches():
    rows = roll("""PRESENT:<br>Mr Tay (East).<br>Unknown-prefix Lee (West).
        <br>Mr Chang (South), Minister for Science and Technology.
        <br>Technology.<br>Mr Lim (North).<br>ABSENT:<br>Dr Ng (North).
        <br>Mr Ong (West): Thank you.<br>Mr Other (East).""")
    assert rows == [("Tay", True), ("Chang", True), ("Lim", True), ("Ng", False)]


def test_a_page_masthead_can_interrupt_the_roll():
    rows = roll("""PRESENT:<br>Mr Lee (West).<p>Column: 518</p>
        <h2>PARLIAMENTARY DEBATES</h2><h2>SINGAPORE</h2>
        <h3>OFFICIAL REPORT</h3><h4>SEVENTH PARLIAMENT</h4>
        <p>The House met at 11:00 AM</p><br>Mr Chia (East).
        <br>Absent:<br>Mr Lim (North).""")
    assert rows == [("Lee", True), ("Chia", True), ("Lim", False)]


def test_presence_in_prose_is_not_a_roll():
    assert roll("<p>Present conditions require action.</p><p>Mr Lee (West)</p>") == []
