import unittest,httpx
from unittest.mock import patch
from configure_deepseek import check_key
class Tests(unittest.TestCase):
 def test_unauthorized(self):
  with patch('configure_deepseek.httpx.get',return_value=httpx.Response(401)):
   models,error=check_key('dummy');self.assertIsNone(models);self.assertIn('401',error)
 def test_timeout(self):
  with patch('configure_deepseek.httpx.get',side_effect=httpx.ReadTimeout('test')):
   models,error=check_key('dummy');self.assertIsNone(models);self.assertIn('超时',error)
 def test_success(self):
  with patch('configure_deepseek.httpx.get',return_value=httpx.Response(200,json={'data':[{'id':'deepseek-chat'}]})):
   models,error=check_key('dummy');self.assertEqual(models,['deepseek-chat']);self.assertIsNone(error)
 def test_bad_body(self):
  with patch('configure_deepseek.httpx.get',return_value=httpx.Response(200,json={'unexpected':True})):
   models,error=check_key('dummy');self.assertIsNone(models);self.assertIsNotNone(error)
if __name__=='__main__':unittest.main()
