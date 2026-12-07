public static class Score
{
    public static int Add(int a, int b)
    {
        int unused = 0; // on purpose: compiler warning CS0219 for the reader tests
        return a + b;
    }

    public static int Double(int a) => a + a + 1; // wrong on purpose: one test fails
}
