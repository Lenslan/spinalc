package demo

import spinal.core._

object FifoVerilog extends App {
  val width = if (args.nonEmpty) args(0).toInt else 16
  SpinalVerilog(new FifoCore(dataWidth = width, depth = 8))
}

object FifoVhdl extends App {
  SpinalVhdl(new FifoCore(dataWidth = 16, depth = 8))
}
