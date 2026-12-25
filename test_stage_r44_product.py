"""r44 product 分区修复单元测试：校验关于本机 r44 静态覆盖包哈希锁定与路径。"""

import unittest

import stage_r44_product as rp


class StageR44ProductTest(unittest.TestCase):
    def test_expected_added_pin_matches_about_r44(self):
        self.assertEqual(rp.ABOUT_R44_PATH, 'overlay/MarblePortAboutR44.apk')
        self.assertEqual(
            rp.EXPECTED_ADDED_SHA256,
            {'overlay/MarblePortAboutR44.apk': rp.ABOUT_R44_SHA256},
        )
        self.assertEqual(len(rp.ABOUT_R44_SHA256), 64)


if __name__ == '__main__':
    unittest.main()
