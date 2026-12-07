using NUnit.Framework;

public class ScoreTests
{
    [Test]
    public void test_REQ_001_a_adds_two_scores()
    {
        Assert.AreEqual(5, Score.Add(2, 3));
    }

    [Test]
    public void test_REQ_001_b_doubles_a_score()
    {
        Assert.AreEqual(8, Score.Double(4));
    }
}
